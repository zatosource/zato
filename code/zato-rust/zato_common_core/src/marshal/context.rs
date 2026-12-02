//! The Python objects that the building of models uses, given by `zato.common.marshal_.api`.

use pyo3::prelude::*;
use pyo3::types::PyDict;

/// The Python objects that the building of models uses, given by `zato.common.marshal_.api` when it is imported.
#[pyclass(frozen, name = "MarshalContext")]
pub struct MarshalContext {
    /// The `ZatoNotGiven` sentinel, which stands for a field that the input does not have.
    pub(crate) not_given: Py<PyAny>,

    /// The `Model` class, whose instances can be the input of a model too.
    pub(crate) model: Py<PyAny>,

    /// The `BaseModel` class, whose instances are accepted as the input of a nested model.
    pub(crate) base_model: Py<PyAny>,

    /// The `Table` class of `SQLAlchemy`, whose instances are never converted.
    pub(crate) table: Py<PyAny>,

    /// The `ElementMissing` exception, raised for a required field that the input does not have.
    pub(crate) element_missing: Py<PyAny>,

    /// The `ElementIsNotAList` exception, raised for a list field whose value is not a list.
    pub(crate) element_is_not_a_list: Py<PyAny>,

    /// The `ModelCtx` class, whose instance is the argument of the `after_created` hook of a model.
    pub(crate) model_ctx: Py<PyAny>,

    /// The Python function that parses a date and time in any format.
    pub(crate) parse_datetime: Py<PyAny>,

    /// The Python function that returns the plan of a model class, building it when the class is used for the first time.
    pub(crate) get_model_plan: Py<PyAny>,

    /// The `datetimez` class, a datetime with a timezone.
    pub(crate) datetimez: Py<PyAny>,

    /// The `isotimestamp` class, the type of fields whose text is converted to its ISO 8601 form.
    pub(crate) isotimestamp: Py<PyAny>,

    /// The `object.__new__` function, which creates an instance of a class without running its constructor.
    pub(crate) object_new: Py<PyAny>,
}

#[pymethods]
impl MarshalContext {
    /// Builds the context from a dict with one key per object.
    #[new]
    fn new(config: &Bound<'_, PyDict>) -> PyResult<Self> {
        let config = config.as_any();

        Ok(Self {
            not_given: config.get_item("not_given")?.unbind(),
            model: config.get_item("model")?.unbind(),
            base_model: config.get_item("base_model")?.unbind(),
            table: config.get_item("table")?.unbind(),
            element_missing: config.get_item("element_missing")?.unbind(),
            element_is_not_a_list: config.get_item("element_is_not_a_list")?.unbind(),
            model_ctx: config.get_item("model_ctx")?.unbind(),
            parse_datetime: config.get_item("parse_datetime")?.unbind(),
            get_model_plan: config.get_item("get_model_plan")?.unbind(),
            datetimez: config.get_item("datetimez")?.unbind(),
            isotimestamp: config.get_item("isotimestamp")?.unbind(),
            object_new: config.get_item("object_new")?.unbind(),
        })
    }
}
