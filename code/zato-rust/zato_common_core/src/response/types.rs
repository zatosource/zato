//! The Python types that the service response depends on, registered once by the server at import time.
//!
//! The classes of the types that services assign to the payload are cached here by type,
//! so the checks of `isinstance` and `hasattr` behind a class run once per type.

use foldhash::HashMap;
use parking_lot::Mutex;
use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyDict, PyType};

use super::kind::TypeClass;

// ################################################################################################################################
// ################################################################################################################################

/// The registered types, set once by `configure_response_types`.
static RESPONSE_TYPES: PyOnceLock<ResponseTypes> = PyOnceLock::new();

/// The Python types and values that the setter and the getter of the payload compare with.
pub(crate) struct ResponseTypes {
    /// The base class of the dataclass models of Zato services.
    pub(crate) model: Py<PyType>,

    /// The class of free-form messages built through dot access.
    pub(crate) message: Py<PyType>,

    /// The class of the payload of a string-based output declaration.
    pub(crate) io_payload: Py<PyType>,

    /// The tuple of the types that are stored as they are.
    pub(crate) direct_payload: Py<PyAny>,

    /// The class of the rows of SQL results, which are not stored as they are.
    pub(crate) keyed_tuple: Py<PyType>,

    /// The name of the JSON data format.
    pub(crate) json_format: Py<PyAny>,

    /// The class of each type assigned to a payload so far, by the address of the type, with the type kept alive.
    type_classes: Mutex<HashMap<usize, (Py<PyType>, TypeClass)>>,

    /// Whether each output model class given to `init` is a model class, by the address of the class.
    model_classes: Mutex<HashMap<usize, (Py<PyAny>, bool)>>,
}

impl ResponseTypes {
    /// Returns the class of the type of a value, computing it on the first value of that type.
    pub(crate) fn classify(&self, value: &Bound<'_, PyAny>) -> PyResult<TypeClass> {
        let value_type = value.get_type();
        let address = value_type.as_ptr().addr();

        // The lock is released before any Python code runs, so no other thread waits for it while it has the GIL ..
        let cached = self.type_classes.lock().get(&address).map(|entry| entry.1);
        if let Some(class) = cached {
            return Ok(class);
        }

        // .. the class is computed without the lock and stored together with the type, which keeps its address valid.
        let class = self.classify_type(&value_type)?;
        self.type_classes.lock().insert(address, (value_type.unbind(), class));
        Ok(class)
    }

    /// Returns the class of a type in the order in which the setter of the payload tests the types.
    fn classify_type(&self, value_type: &Bound<'_, PyType>) -> PyResult<TypeClass> {
        let py = value_type.py();

        if value_type.hasattr(intern!(py, "__next__"))? {
            return Ok(TypeClass::Iterator);
        }

        if value_type.is_subclass_of::<PyDict>()? {
            return Ok(TypeClass::Dict);
        }

        if value_type.is_subclass(self.message.bind(py))? {
            return Ok(TypeClass::Message);
        }

        // The rows of SQL results are tuples, yet they are not stored as they are ..
        if value_type.is_subclass(self.direct_payload.bind(py))? && !value_type.is_subclass(self.keyed_tuple.bind(py))? {
            return Ok(TypeClass::Direct);
        }

        // .. a model is tested before to_dict, which every model has.
        if value_type.is_subclass(self.model.bind(py))? {
            return Ok(TypeClass::Model);
        }

        if value_type.hasattr(intern!(py, "to_dict"))? {
            return Ok(TypeClass::ToDict);
        }

        if value_type.hasattr(intern!(py, "to_json"))? {
            return Ok(TypeClass::ToJson);
        }

        Ok(TypeClass::Unsupported)
    }

    /// Returns whether an output model class is a subclass of the model class, computing it once per class.
    pub(crate) fn is_model_class(&self, output_model_class: &Bound<'_, PyAny>) -> PyResult<bool> {
        let address = output_model_class.as_ptr().addr();

        // The lock is released before any Python code runs ..
        let cached = self.model_classes.lock().get(&address).map(|entry| entry.1);
        if let Some(is_model) = cached {
            return Ok(is_model);
        }

        // .. only a class can be a model class, a generic alias such as a list of models cannot.
        let is_model = match output_model_class.cast::<PyType>() {
            Ok(class) => class.is_subclass(self.model.bind(output_model_class.py()))?,
            Err(_) => false,
        };

        self.model_classes
            .lock()
            .insert(address, (output_model_class.clone().unbind(), is_model));
        Ok(is_model)
    }
}

// ################################################################################################################################
// ################################################################################################################################

/// Returns the registered types, which the server registers when it imports its response module.
pub(crate) fn response_types(py: Python<'_>) -> PyResult<&ResponseTypes> {
    RESPONSE_TYPES
        .get(py)
        .ok_or_else(|| PyException::new_err("Response types are not configured, call configure_response_types first"))
}

/// Returns one entry of the configuration of the response types.
fn config_item<'py>(config: &Bound<'py, PyDict>, key: &str) -> PyResult<Bound<'py, PyAny>> {
    config
        .get_item(key)?
        .ok_or_else(|| PyException::new_err(format!("Missing key `{key}` in the configuration of response types")))
}

/// Returns one entry of the configuration of the response types that is a class.
fn config_type(config: &Bound<'_, PyDict>, key: &str) -> PyResult<Py<PyType>> {
    let item = config_item(config, key)?;
    let out = item.cast_into::<PyType>()?;
    Ok(out.unbind())
}

/// Registers the Python types that the service response depends on.
///
/// The configuration is a dict with the keys `model`, `message`, `io_payload`, `direct_payload`,
/// `keyed_tuple` and `json_format`. The types can be registered once per process.
#[pyfunction]
pub fn configure_response_types(config: &Bound<'_, PyDict>) -> PyResult<()> {
    let py = config.py();

    let types = ResponseTypes {
        model: config_type(config, "model")?,
        message: config_type(config, "message")?,
        io_payload: config_type(config, "io_payload")?,
        direct_payload: config_item(config, "direct_payload")?.unbind(),
        keyed_tuple: config_type(config, "keyed_tuple")?,
        json_format: config_item(config, "json_format")?.unbind(),
        type_classes: Mutex::new(HashMap::default()),
        model_classes: Mutex::new(HashMap::default()),
    };

    RESPONSE_TYPES
        .set(py, types)
        .map_err(|_types| PyException::new_err("Response types are already configured"))
}

// ################################################################################################################################
// ################################################################################################################################
