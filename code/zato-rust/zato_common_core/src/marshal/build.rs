//! The building of model instances from input.

use pyo3::exceptions::{PyAttributeError, PyException, PyRecursionError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString};

use super::context::MarshalContext;
use super::path::{PathStep, validation_error};
use super::plan::{Construction, FieldPlan, ModelPlan, Shape};
use super::values::{ParseKind, convert};

/// How many nested models and elements of lists of models can be entered from the top-level model.
const MAX_DEPTH: usize = 1_000;

/// What the building of one top-level model shares across all of its nested models.
pub struct BuildScope<'scope, 'py> {
    /// The Python objects that the building of models uses.
    pub context: &'scope MarshalContext,

    /// The service that the model is built for, given to the `after_created` hook.
    pub service: &'scope Bound<'py, PyAny>,
}

/// How the values of fields are read from an input.
enum Reader<'source, 'py> {
    /// The input is a dict and its items are read directly.
    Dict(&'source Bound<'py, PyDict>),

    /// The input is of a subclass of dict, or any mapping, and its `get` method is called.
    Mapping(&'source Bound<'py, PyAny>),

    /// The input is a model and its attributes are read.
    Model(&'source Bound<'py, PyAny>),

    /// The input has no fields.
    Nothing,
}

impl<'source, 'py> Reader<'source, 'py> {
    /// Returns the reader of the input of a model.
    fn of_input(context: &MarshalContext, input: &'source Bound<'py, PyAny>) -> PyResult<Self> {
        let reader = if let Ok(dict) = input.cast_exact::<PyDict>() {
            Self::Dict(dict)
        } else if input.is_instance_of::<PyDict>() {
            Self::Mapping(input)
        } else if input.is_instance(context.model.bind(input.py()))? {
            Self::Model(input)
        } else {
            Self::Nothing
        };

        Ok(reader)
    }

    /// Returns the reader of extra data, which is used only if it is not empty.
    fn of_extra(extra: Option<&'source Bound<'py, PyAny>>) -> PyResult<Option<Self>> {
        let Some(extra) = extra else {
            return Ok(None);
        };

        if !extra.is_truthy()? {
            return Ok(None);
        }

        let reader = extra.cast_exact::<PyDict>().map_or(Self::Mapping(extra), Self::Dict);

        Ok(Some(reader))
    }

    /// Returns the value of a field, or None if the input does not have it.
    fn read(&self, name: &Bound<'py, PyString>, not_given: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
        let value = match self {
            Self::Dict(dict) => dict.get_item(name)?,
            Self::Mapping(mapping) => Some(mapping.call_method1(intern!(name.py(), "get"), (name, not_given))?),

            // Only a missing attribute means that the field is not given, any other error is reported.
            Self::Model(model) => match model.getattr(name) {
                Ok(value) => Some(value),
                Err(error) if error.is_instance_of::<PyAttributeError>(name.py()) => None,
                Err(error) => return Err(error),
            },
            Self::Nothing => None,
        };

        // An input can give the sentinel of a missing field as its value too.
        Ok(value.filter(|value| !value.is(not_given)))
    }
}

/// Returns an error about a value of a field that could not be converted to the type of the field.
fn parse_error(value: &Bound<'_, PyAny>, name: &Py<PyString>, input: &Bound<'_, PyAny>, error: &PyErr) -> PyErr {
    let py = value.py();

    let message = (|| -> PyResult<String> {
        let value_repr = value.repr()?;
        let name = name.bind(py);
        let error = error.value(py).str()?;
        let input = input.str()?;
        Ok(format!(
            "Value `{value_repr}` of field {name} could not be parsed -> {error} -> {input}"
        ))
    })();

    match message {
        Ok(message) => PyException::new_err(message),
        Err(error) => error,
    }
}

/// Returns the plan of the class of the nested model of a field, or of the elements of its list of models.
fn nested_plan<'field>(context: &MarshalContext, field: &'field FieldPlan, py: Python<'_>) -> PyResult<&'field ModelPlan> {
    let plan = field.model_plan.get_or_try_init(py, || -> PyResult<Py<ModelPlan>> {
        let model_class = field
            .model_class
            .as_ref()
            .ok_or_else(|| PyException::new_err("The field has no model class"))?;
        let plan = context.get_model_plan.bind(py).call1((model_class,))?.cast_into::<ModelPlan>()?;
        Ok(plan.unbind())
    })?;

    Ok(plan.get())
}

/// Returns the step of the path that enters a field, refusing to go deeper than the limit.
fn enter<'step>(field: &'step FieldPlan, path: Option<&'step PathStep<'step>>, index: Option<usize>) -> PyResult<PathStep<'step>> {
    let depth = path.map_or(1, |parent| parent.depth.saturating_add(1));

    if depth > MAX_DEPTH {
        return Err(PyRecursionError::new_err(format!(
            "Models are nested deeper than {MAX_DEPTH} levels"
        )));
    }

    Ok(PathStep {
        parent: path,
        name: &field.name,
        index,
        depth,
    })
}

/// Builds a nested model from its dict or model, which are the only inputs that model fields can be read from.
fn build_nested<'py>(
    scope: &BuildScope<'_, 'py>,
    field: &FieldPlan,
    value: Option<&Bound<'py, PyAny>>,
    path: Option<&PathStep<'_>>,
) -> PyResult<Bound<'py, PyAny>> {
    let context = scope.context;
    let py = scope.service.py();

    let Some(value) = value else {
        return Err(validation_error(context.element_missing.bind(py), &field.name, path));
    };

    if !value.is_instance_of::<PyDict>() && !value.is_instance(context.base_model.bind(py))? {
        return Err(validation_error(context.element_missing.bind(py), &field.name, path));
    }

    let plan = nested_plan(context, field, py)?;
    let step = enter(field, path, None)?;

    build_model(scope, plan, value, None, Some(&step))
}

/// Makes sure that the value of a list field is a list.
fn ensure_list<'value, 'py>(
    context: &MarshalContext,
    field: &FieldPlan,
    value: &'value Bound<'py, PyAny>,
    path: Option<&PathStep<'_>>,
) -> PyResult<&'value Bound<'py, PyList>> {
    value
        .cast::<PyList>()
        .map_err(|_error| validation_error(context.element_is_not_a_list.bind(value.py()), &field.name, path))
}

/// Builds a model from each element of a list.
fn build_list<'py>(
    scope: &BuildScope<'_, 'py>,
    field: &FieldPlan,
    list: &Bound<'py, PyList>,
    path: Option<&PathStep<'_>>,
) -> PyResult<Bound<'py, PyAny>> {
    let py = list.py();
    let plan = nested_plan(scope.context, field, py)?;
    let out = PyList::empty(py);

    for (index, element) in list.iter().enumerate() {
        let step = enter(field, path, Some(index))?;
        let instance = build_model(scope, plan, &element, None, Some(&step))?;
        out.append(instance)?;
    }

    Ok(out.into_any())
}

/// Returns the value of a field from what the input gave for it, or None if there is no value.
fn field_value<'py>(
    scope: &BuildScope<'_, 'py>,
    field: &FieldPlan,
    value: Option<Bound<'py, PyAny>>,
    input: &Bound<'py, PyAny>,
    path: Option<&PathStep<'_>>,
) -> PyResult<Option<Bound<'py, PyAny>>> {
    let context = scope.context;
    let mut value = value;

    // A value of a scalar type is converted to that type, except for an empty one and for SQLAlchemy Table objects ..
    if field.parse != ParseKind::Nothing
        && let Some(given) = &value
        && given.is_truthy()?
        && !given.is_instance(context.table.bind(given.py()))?
    {
        let converted = convert(context, field.parse, given).map_err(|error| parse_error(given, &field.name, input, &error))?;
        value = Some(converted);
    }

    match field.shape {
        Shape::Scalar => {}

        // .. a nested model is built from its dict, unless it is an optional one that the input does not have or gives as None ..
        Shape::Model => {
            if field.is_required {
                value = Some(build_nested(scope, field, value.as_ref(), path)?);
            } else if let Some(given) = &value
                && !given.is_none()
            {
                value = Some(build_nested(scope, field, Some(given), path)?);
            }
        }

        // .. a required list needs to be a list, and so does a non-empty list of models, whose elements are built from their dicts.
        Shape::List => {
            if let Some(given) = &value {
                if field.is_required {
                    ensure_list(context, field, given, path)?;
                }
                if field.model_class.is_some() && given.is_truthy()? {
                    let list = ensure_list(context, field, given, path)?;
                    value = Some(build_list(scope, field, list, path)?);
                }
            }
        }
    }

    Ok(value)
}

/// Returns the value of a field that the input does not have - its default, an error for a required field,
/// or the empty value of its type.
fn missing_value<'py>(
    context: &MarshalContext,
    field: &FieldPlan,
    path: Option<&PathStep<'_>>,
    py: Python<'py>,
) -> PyResult<Bound<'py, PyAny>> {
    if let Some(default) = &field.default {
        return Ok(default.bind(py).clone());
    }

    if let Some(default_factory) = &field.default_factory {
        return default_factory.bind(py).call0();
    }

    if field.is_required {
        return Err(validation_error(context.element_missing.bind(py), &field.name, path));
    }

    field.missing_factory.bind(py).call0()
}

/// Builds an instance of a model class from a dict or from another model, validating it against the declaration of the class.
pub fn build_model<'py>(
    scope: &BuildScope<'_, 'py>,
    plan: &ModelPlan,
    input: &Bound<'py, PyAny>,
    extra: Option<&Bound<'py, PyAny>>,
    path: Option<&PathStep<'_>>,
) -> PyResult<Bound<'py, PyAny>> {
    let py = input.py();
    let context = scope.context;
    let not_given = context.not_given.bind(py);
    let data_class = plan.data_class.bind(py);

    // How the values of fields are read from the input, with extra data taking precedence,
    // though only for the fields of the top-level model ..
    let reader = Reader::of_input(context, input)?;
    let extra_reader = if path.is_none() { Reader::of_extra(extra)? } else { None };

    // .. an instance whose __dict__ is filled in is created first and its __dict__ receives the values directly,
    // without any side effects that could be observed if a field turns out to be invalid ..
    let created = if plan.construction == Construction::InstanceDict {
        Some(context.object_new.bind(py).call1((data_class,))?)
    } else {
        None
    };

    let attrs = match &created {
        Some(instance) => instance.getattr(intern!(py, "__dict__"))?.cast_into::<PyDict>()?,
        None => PyDict::new(py),
    };

    // .. go through each field in the order of their names ..
    for field in &plan.fields {
        let name = field.name.bind(py);

        let mut value = match &extra_reader {
            Some(extra_reader) => extra_reader.read(name, not_given)?,
            None => None,
        };
        if value.is_none() {
            value = reader.read(name, not_given)?;
        }

        let value = match field_value(scope, field, value, input, path)? {
            Some(value) => value,
            None => missing_value(context, field, path, py)?,
        };

        attrs.set_item(name, value)?;
    }

    // .. the values are given to the constructor that the dataclass defines, or set one by one ..
    let instance = match created {
        Some(instance) => instance,
        None => {
            if plan.construction == Construction::Initializer {
                data_class.call((), Some(&attrs))?
            } else {
                let instance = data_class.call0()?;
                for (name, value) in attrs.iter() {
                    instance.setattr(name.cast_into::<PyString>()?, value)?;
                }
                instance
            }
        }
    };

    // .. and the post-creation hook is run.
    if plan.has_after_created {
        let ctx = context.model_ctx.bind(py).call0()?;
        ctx.setattr(intern!(py, "service"), scope.service)?;
        ctx.setattr(intern!(py, "data"), input)?;
        ctx.setattr(intern!(py, "DataClass"), data_class)?;

        instance.call_method1(intern!(py, "after_created"), (ctx,))?;
    }

    Ok(instance)
}
