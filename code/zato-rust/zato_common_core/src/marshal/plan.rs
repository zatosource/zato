//! The decisions about the fields of a model class, made once per class.

use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyDict, PyString};

use super::build::{BuildScope, build_model};
use super::context::MarshalContext;
use super::values::ParseKind;

/// The decisions about one field, as the Python plan builder gives them.
///
/// These are its name, whether it is required, its type, whether it is a nested model, whether it is a list,
/// the class of its model or of the elements of its list, its default, the factory of its default
/// and the factory of its empty value.
type FieldPlanItem<'py> = (
    Bound<'py, PyString>,
    bool,
    Bound<'py, PyAny>,
    bool,
    bool,
    Bound<'py, PyAny>,
    Bound<'py, PyAny>,
    Bound<'py, PyAny>,
    Bound<'py, PyAny>,
);

/// What a field contains.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Shape {
    /// A value of any type other than a model or a list.
    Scalar,

    /// A nested model.
    Model,

    /// A list, of models or of values of any other type.
    List,
}

/// How an instance of a model class is created.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Construction {
    /// The instance is created without running a constructor and its __dict__ is filled in,
    /// which is all that its constructor and its __setattr__ would do with the values of its fields.
    InstanceDict,

    /// The values of fields are given to the constructor that the dataclass defines.
    Initializer,

    /// The instance is created without arguments and its fields are set one by one.
    Attributes,
}

/// What is done with one field of a model.
pub(crate) struct FieldPlan {
    /// The name of the field, which is also its key in the input.
    pub(crate) name: Py<PyString>,

    /// Whether the input needs to have the field.
    pub(crate) is_required: bool,

    /// The conversion of the value of the field.
    pub(crate) parse: ParseKind,

    /// What the field contains.
    pub(crate) shape: Shape,

    /// The class of the nested model, or of the elements of a list of models.
    pub(crate) model_class: Option<Py<PyAny>>,

    /// The plan of the class of the nested model, or of the elements of a list of models, found when it is used for the first time.
    pub(crate) model_plan: PyOnceLock<Py<ModelPlan>>,

    /// The default value of the field.
    pub(crate) default: Option<Py<PyAny>>,

    /// The function that creates the default value of the field.
    pub(crate) default_factory: Option<Py<PyAny>>,

    /// The function that creates the empty value of an optional field without a default that the input does not have.
    pub(crate) missing_factory: Py<PyAny>,
}

/// What is done with a model class, decided when the class is used for the first time.
#[pyclass(frozen, name = "ModelPlan")]
pub struct ModelPlan {
    /// The Python objects that the building of models uses.
    pub(crate) context: Py<MarshalContext>,

    /// The model class.
    pub(crate) data_class: Py<PyAny>,

    /// What is done with each field, in the order of their names.
    pub(crate) fields: Vec<FieldPlan>,

    /// How an instance of the class is created.
    pub(crate) construction: Construction,

    /// Whether the class has the `after_created` hook.
    pub(crate) has_after_created: bool,
}

/// Returns what is done with one field, from what the Python plan builder decided about it.
fn field_plan(context: &MarshalContext, item: &Bound<'_, PyAny>) -> PyResult<FieldPlan> {
    let (name, is_required, field_type, is_model, is_list, model_class, default, default_factory, missing_factory): FieldPlanItem<'_> =
        item.extract()?;

    let shape = if is_model {
        Shape::Model
    } else if is_list {
        Shape::List
    } else {
        Shape::Scalar
    };

    let model_class = if model_class.is_none() { None } else { Some(model_class.unbind()) };
    let default = if default.is(&context.not_given) {
        None
    } else {
        Some(default.unbind())
    };
    let default_factory = if default_factory.is_none() {
        None
    } else {
        Some(default_factory.unbind())
    };

    Ok(FieldPlan {
        name: name.unbind(),
        is_required,
        parse: ParseKind::of_type(context, &field_type),
        shape,
        model_class,
        model_plan: PyOnceLock::new(),
        default,
        default_factory,
        missing_factory: missing_factory.unbind(),
    })
}

#[pymethods]
impl ModelPlan {
    /// Builds the plan from the context, the model class, the decisions about its fields and how its instances are created.
    #[new]
    fn new(config: &Bound<'_, PyDict>) -> PyResult<Self> {
        let config = config.as_any();

        let context: Py<MarshalContext> = config.get_item("context")?.extract()?;
        let data_class = config.get_item("data_class")?.unbind();
        let has_init: bool = config.get_item("has_init")?.extract()?;
        let builds_dict: bool = config.get_item("builds_dict")?.extract()?;
        let has_after_created: bool = config.get_item("has_after_created")?.extract()?;

        let construction = if builds_dict {
            Construction::InstanceDict
        } else if has_init {
            Construction::Initializer
        } else {
            Construction::Attributes
        };

        let mut fields = Vec::new();
        for item in config.get_item("fields")?.try_iter()? {
            fields.push(field_plan(context.get(), &item?)?);
        }

        Ok(Self {
            context,
            data_class,
            fields,
            construction,
            has_after_created,
        })
    }

    /// The model class that this plan is for.
    #[getter]
    fn data_class(&self, py: Python<'_>) -> Py<PyAny> {
        self.data_class.clone_ref(py)
    }

    /// Builds an instance of the model class from a dict or from another model, validating it against the declaration
    /// of the class. Extra data takes precedence over the input for the fields of this model.
    #[pyo3(signature = (service, current, extra=None))]
    fn build<'py>(
        &self,
        service: &Bound<'py, PyAny>,
        current: &Bound<'py, PyAny>,
        extra: Option<&Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let scope = BuildScope {
            context: self.context.get(),
            service,
        };

        build_model(&scope, self, current, extra, None)
    }
}
