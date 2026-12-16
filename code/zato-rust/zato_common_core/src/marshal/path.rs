//! The paths of fields from the top-level model and the validation errors that name them.

use pyo3::prelude::*;
use pyo3::types::PyString;

/// The separator of the names in the path of a field.
const PATH_SEPARATOR: &str = "/";

/// One step of the path from the top-level model to the model being built, kept on the stack.
pub struct PathStep<'step> {
    /// The step of the model that contains the field of this step, None for a field of the top-level model.
    pub parent: Option<&'step Self>,

    /// The name of the field that this step enters.
    pub name: &'step Py<PyString>,

    /// The index of the element of a list field that this step enters, None for a nested model.
    pub index: Option<usize>,

    /// How many steps there are from the top-level model, this one included.
    pub depth: usize,
}

/// Returns the path of a field, e.g. `/phone_list[2]/attr_list[1]/name`.
fn element_path(py: Python<'_>, name: &Py<PyString>, path: Option<&PathStep<'_>>) -> PyResult<String> {
    let mut segments = vec![name.bind(py).to_str()?.to_owned()];

    // Each step adds the name of its field, with the index of the element of a list if it enters one ..
    let mut step = path;
    while let Some(current) = step {
        let step_name = current.name.bind(py).to_str()?;
        let segment = current
            .index
            .map_or_else(|| step_name.to_owned(), |index| format!("{step_name}[{index}]"));
        segments.push(segment);
        step = current.parent;
    }

    // .. and the path is presented from the top-level model down.
    segments.reverse();
    let joined = segments.join(PATH_SEPARATOR);

    Ok(format!("{PATH_SEPARATOR}{joined}"))
}

/// Returns a validation error of a given class about a field, with the path to the field from the top-level model.
pub fn validation_error(error_class: &Bound<'_, PyAny>, name: &Py<PyString>, path: Option<&PathStep<'_>>) -> PyErr {
    let py = error_class.py();

    // An error in building the error itself is reported in its place.
    let error = element_path(py, name, path).and_then(|elem_path| error_class.call1((elem_path,)));

    match error {
        Ok(error) => PyErr::from_value(error),
        Err(error) => error,
    }
}
