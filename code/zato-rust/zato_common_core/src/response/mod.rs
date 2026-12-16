//! The response of one invocation of a Zato service - its payload, status, headers and content type.
//!
//! The setter of the payload stores the value that a service assigns together with the kind of that value.
//! Dicts, lists, strings, bytes and numbers are stored after one comparison of their exact type,
//! and the channel serializes the payload after the service returns.

/// The kinds of payloads and the classes of the types assigned to them.
pub mod kind;

/// The Python types that the response depends on.
pub mod types;

use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

use kind::{PayloadKind, TypeClass};
use types::{ResponseTypes, response_types};

// ################################################################################################################################
// ################################################################################################################################

/// The result of an invocation that succeeded.
const RESULT_OK: &str = "ZATO_OK";

/// The HTTP status of a response unless the service sets another one.
const STATUS_CODE_OK: u16 = 200;

/// The reason phrase of the default HTTP status.
const STATUS_MESSAGE_OK: &str = "OK";

/// The content type of a response unless the service or the channel sets another one.
const CONTENT_TYPE_DEFAULT: &str = "text/plain";

// ################################################################################################################################
// ################################################################################################################################

/// The response of one invocation of a service, created for each invocation.
#[pyclass(module = "zato_common_core")]
pub struct Response {
    /// The result of the invocation, `ZATO_OK` unless the service sets another one.
    #[pyo3(get, set)]
    result: Py<PyAny>,

    /// Details of the result.
    #[pyo3(get, set)]
    result_details: Py<PyAny>,

    /// The correlation ID of the invocation.
    #[pyo3(get, set)]
    cid: Py<PyAny>,

    /// The data format of the channel that invoked the service.
    #[pyo3(get, set)]
    data_format: Py<PyAny>,

    /// The HTTP headers that the service adds to the response.
    #[pyo3(get, set)]
    headers: Py<PyAny>,

    /// The HTTP status of the response.
    #[pyo3(get, set)]
    status_code: Py<PyAny>,

    /// The reason phrase of the HTTP status.
    #[pyo3(get, set)]
    status_message: Py<PyAny>,

    /// The input and output declarations of the service, if it has any.
    #[pyo3(get, set)]
    io: Py<PyAny>,

    /// Whether the content type was set after the response was created.
    #[pyo3(get, set)]
    content_type_changed: bool,

    /// The content type of the response.
    content_type: Py<PyAny>,

    /// The payload as it was last assigned or created.
    payload: Py<PyAny>,

    /// What the payload currently is.
    kind: PayloadKind,

    /// Whether a string-based output declaration filters the payload through the names it declares.
    has_io_output: bool,

    /// The model class that the first read of the payload creates an instance of, until anything is assigned.
    output_model_class: Option<Py<PyAny>>,

    /// Whether the payload is a model that the first read of the payload created.
    payload_vivified: bool,
}

#[pymethods]
impl Response {
    /// Creates the response of one invocation, with the status `200 OK` and an empty payload.
    #[new]
    fn new(py: Python<'_>) -> Self {
        let empty = intern!(py, "");

        Self {
            result: intern!(py, RESULT_OK).clone().into_any().unbind(),
            result_details: empty.clone().into_any().unbind(),
            cid: py.None(),
            data_format: py.None(),
            headers: PyDict::new(py).into_any().unbind(),
            status_code: PyInt::new(py, STATUS_CODE_OK).into_any().unbind(),
            status_message: intern!(py, STATUS_MESSAGE_OK).clone().into_any().unbind(),
            io: py.None(),
            content_type_changed: false,
            content_type: intern!(py, CONTENT_TYPE_DEFAULT).clone().into_any().unbind(),
            payload: empty.clone().into_any().unbind(),
            kind: PayloadKind::Unset,
            has_io_output: false,
            output_model_class: None,
            payload_vivified: false,
        }
    }

    /// Returns the length of the payload.
    fn __len__(&self, py: Python<'_>) -> PyResult<usize> {
        self.payload.bind(py).len()
    }

    /// Prepares the payload for the input and output declarations of the service.
    ///
    /// A string-based declaration with output creates the payload that filters the names it declares.
    /// A dataclass-based declaration with an output model lets the first read of the payload create the model.
    /// Any other service receives a free-form message on the first read of its payload.
    #[pyo3(signature = (cid, io, data_format, output_model_class=None))]
    fn init(
        &mut self,
        cid: Bound<'_, PyAny>,
        io: Bound<'_, PyAny>,
        data_format: Bound<'_, PyAny>,
        output_model_class: Option<Bound<'_, PyAny>>,
    ) -> PyResult<()> {
        let py = cid.py();

        // A service without input and output declarations has a free-form payload ..
        if !io.is_truthy()? {
            self.kind = PayloadKind::PendingMessage;
        }
        // .. a string-based declaration either filters the payload through the declared names or leaves it free-form ..
        else if !io.getattr(intern!(py, "is_dataclass"))?.is_truthy()? {
            if io.getattr(intern!(py, "has_output_declared"))?.is_truthy()? {
                let types = response_types(py)?;
                let names = io.getattr(intern!(py, "all_output_elem_names"))?;
                let payload = types.io_payload.bind(py).call1((&io, names, &cid, &data_format))?;
                self.payload = payload.unbind();
                self.kind = PayloadKind::IOPayload;
                self.has_io_output = true;
            } else {
                self.kind = PayloadKind::PendingMessage;
            }
        }
        // .. a dataclass-based declaration with output lets the first read create the model, unless the output
        // is a list of models, which cannot be created up front ..
        else if io.getattr(intern!(py, "has_output_declared"))?.is_truthy()? {
            if let Some(output_model_class) = output_model_class {
                let types = response_types(py)?;
                if types.is_model_class(&output_model_class)? {
                    self.output_model_class = Some(output_model_class.unbind());
                }
            }
        }
        // .. and a dataclass-based declaration of input only has a free-form payload.
        else {
            self.kind = PayloadKind::PendingMessage;
        }

        self.cid = cid.unbind();
        self.io = io.unbind();
        self.data_format = data_format.unbind();

        Ok(())
    }

    /// Returns the content type of the response.
    #[getter]
    fn content_type(&self, py: Python<'_>) -> Py<PyAny> {
        self.content_type.clone_ref(py)
    }

    /// Sets the content type of the response and records that it was changed.
    #[setter]
    fn set_content_type(&mut self, value: Bound<'_, PyAny>) {
        self.content_type = value.unbind();
        self.content_type_changed = true;
    }

    /// Returns the payload, creating the model or the free-form message on the first read if nothing was assigned.
    #[getter]
    fn payload(&mut self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match self.kind {
            // A model is created through __new__ because models commonly do not accept their fields in __init__ ..
            PayloadKind::Unset => {
                if let Some(output_model_class) = &self.output_model_class {
                    let output_model_class = output_model_class.bind(py);
                    let model = output_model_class.call_method1(intern!(py, "__new__"), (output_model_class,))?;
                    self.payload = model.unbind();
                    self.kind = PayloadKind::Model;
                    self.payload_vivified = true;
                }
            }

            // .. a free-form message is created for services that build their payload through dot access ..
            PayloadKind::PendingMessage => {
                let types = response_types(py)?;
                let message = types.message.bind(py).call0()?;
                self.payload = message.unbind();
                self.kind = PayloadKind::Message;
            }

            // .. and a model assigned under the JSON data format is read back as a dict.
            PayloadKind::ModelAsDict => {
                let data = self.payload.bind(py).call_method0(intern!(py, "to_dict"))?;
                self.payload = data.unbind();
                self.kind = PayloadKind::Dict;
            }

            _ => {}
        }

        Ok(self.payload.clone_ref(py))
    }

    /// Stores what a service assigns to its payload.
    #[setter]
    fn set_payload(&mut self, value: Bound<'_, PyAny>) -> PyResult<()> {
        // An explicit assignment is authoritative, so no model is created on a read from now on.
        self.output_model_class = None;
        self.payload_vivified = false;

        // The types that services assign most often are stored after one comparison of their exact type ..
        if value.is_exact_instance_of::<PyDict>() {
            return self.assign_dict(value);
        }

        let kind = if value.is_exact_instance_of::<PyString>() {
            PayloadKind::Text
        } else if value.is_exact_instance_of::<PyList>() {
            PayloadKind::List
        } else if value.is_exact_instance_of::<PyInt>() {
            PayloadKind::Scalar
        } else if value.is_exact_instance_of::<PyBytes>() {
            PayloadKind::Bytes
        } else if value.is_exact_instance_of::<PyTuple>() {
            PayloadKind::List
        } else if value.is_exact_instance_of::<PyFloat>() || value.is_exact_instance_of::<PyBool>() {
            PayloadKind::Scalar
        } else {
            // .. and any other type is assigned according to its class.
            return self.assign_by_class(value);
        };

        self.store(value, kind);
        Ok(())
    }

    /// Returns whether a string-based output declaration filters the payload.
    #[getter]
    const fn has_io_output(&self) -> bool {
        self.has_io_output
    }

    /// Sets whether a string-based output declaration filters the payload.
    #[setter]
    const fn set_has_io_output(&mut self, value: bool) {
        self.has_io_output = value;
    }

    /// Returns whether the payload is a model that the first read of the payload created.
    #[getter]
    const fn payload_vivified(&self) -> bool {
        self.payload_vivified
    }

    /// Returns the name of the kind of the payload.
    #[getter]
    const fn payload_kind(&self) -> &'static str {
        self.kind.name()
    }

    /// Returns the payload as it was stored, without turning a model into a dict.
    fn raw_payload(&self, py: Python<'_>) -> Py<PyAny> {
        self.payload.clone_ref(py)
    }

    /// Stores the body that the channel serialized from the payload.
    fn set_encoded(&mut self, body: Bound<'_, PyAny>) {
        self.output_model_class = None;
        self.payload_vivified = false;
        self.store(body, PayloadKind::Encoded);
    }
}

impl Response {
    /// Stores a value of a known kind as the payload.
    fn store(&mut self, value: Bound<'_, PyAny>, kind: PayloadKind) {
        self.payload = value.unbind();
        self.kind = kind;
    }

    /// Stores a dict, or passes it to the payload of a string-based output declaration, which takes the declared names.
    fn assign_dict(&mut self, value: Bound<'_, PyAny>) -> PyResult<()> {
        if self.has_io_output {
            let py = value.py();
            let _ = self.payload.bind(py).call_method1(intern!(py, "set_payload_attrs"), (value,))?;
        } else {
            self.store(value, PayloadKind::Dict);
        }
        Ok(())
    }

    /// Assigns a value of a type other than the common ones, in the order of the classes of its type.
    fn assign_by_class(&mut self, value: Bound<'_, PyAny>) -> PyResult<()> {
        let py = value.py();
        let types = response_types(py)?;
        let class = types.classify(&value)?;

        match class {
            TypeClass::Iterator => self.store(value, PayloadKind::Iterator),
            TypeClass::Dict => return self.assign_dict(value),
            TypeClass::Message => self.store(value, PayloadKind::Message),
            TypeClass::Direct => self.store(value, PayloadKind::Other),

            // Anything else goes through a string-based output declaration if there is one ..
            TypeClass::Model | TypeClass::ToDict | TypeClass::ToJson | TypeClass::Unsupported => {
                if self.has_io_output {
                    let _ = self.payload.bind(py).call_method1(intern!(py, "set_payload_attrs"), (value,))?;
                }
                // .. and a value that is not truthy is not assigned at all.
                else if value.is_truthy()? {
                    self.assign_serializable(value, class, types)?;
                }
            }
        }

        Ok(())
    }

    /// Assigns a model or an object that serializes itself, without an output declaration.
    fn assign_serializable(&mut self, value: Bound<'_, PyAny>, class: TypeClass, types: &ResponseTypes) -> PyResult<()> {
        let py = value.py();

        match class {
            // A model under the JSON data format is read back as a dict, and the channel serializes the model itself ..
            TypeClass::Model => {
                let is_json = self.data_format.bind(py).eq(types.json_format.bind(py))?;
                let kind = if is_json { PayloadKind::ModelAsDict } else { PayloadKind::Model };
                self.store(value, kind);
            }

            // .. other objects are stored as they serialize themselves ..
            TypeClass::ToDict => {
                let data = value.call_method0(intern!(py, "to_dict"))?;
                self.store(data, PayloadKind::Other);
            }

            TypeClass::ToJson => {
                let data = value.call_method0(intern!(py, "to_json"))?;
                self.store(data, PayloadKind::Other);
            }

            // .. and nothing else can be serialized without an output declaration.
            TypeClass::Iterator | TypeClass::Dict | TypeClass::Message | TypeClass::Direct | TypeClass::Unsupported => {
                let message = format!("Cannot serialise value without I/O output declaration ({})", value.str()?);
                return Err(PyException::new_err(message));
            }
        }

        Ok(())
    }
}

// ################################################################################################################################
// ################################################################################################################################
