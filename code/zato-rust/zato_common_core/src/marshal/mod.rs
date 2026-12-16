//! Building of Zato models from the dicts of service input, with their validation.
//!
//! Python decides once per model class what is done with each of its fields and hands the decisions
//! to a `ModelPlan`. Each input is then read, converted, validated and turned into a model instance here.

/// The building of model instances from input.
mod build;

/// The Python objects that the building of models uses.
pub mod context;

/// The paths of fields from the top-level model and the validation errors that name them.
mod path;

/// The decisions about the fields of a model class, made once per class.
pub mod plan;

/// The conversion of the values of scalar fields to their types.
mod values;
