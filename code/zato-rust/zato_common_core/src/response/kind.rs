//! The kinds of the payload of a service response and the classes of the types that services assign to it.

// ################################################################################################################################
// ################################################################################################################################

/// What the payload of a service response currently is, which decides what the getter of the payload returns.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum PayloadKind {
    /// Nothing was assigned and the payload is the empty string that a new response starts with.
    Unset,

    /// Nothing was assigned and a free-form message is created on the first read of the payload.
    PendingMessage,

    /// A free-form message that services build through dot access.
    Message,

    /// A dict assigned by the service.
    Dict,

    /// A list or a tuple assigned by the service.
    List,

    /// A string assigned by the service.
    Text,

    /// Bytes assigned by the service.
    Bytes,

    /// A number or a boolean assigned by the service.
    Scalar,

    /// A model assigned by the service under a data format other than JSON.
    Model,

    /// A model assigned under the JSON data format, which the getter turns into a dict on the first read.
    ModelAsDict,

    /// An iterator, used for streamed responses.
    Iterator,

    /// The payload of a string-based output declaration.
    IOPayload,

    /// The serialized body that the channel stored after the service returned.
    Encoded,

    /// Any other object, stored as the service assigned it or as its `to_dict` or `to_json` returned it.
    Other,
}

impl PayloadKind {
    /// Returns the name of the kind as Python code sees it.
    pub(crate) const fn name(self) -> &'static str {
        match self {
            Self::Unset => "unset",
            Self::PendingMessage => "pending_message",
            Self::Message => "message",
            Self::Dict => "dict",
            Self::List => "list",
            Self::Text => "text",
            Self::Bytes => "bytes",
            Self::Scalar => "scalar",
            Self::Model => "model",
            Self::ModelAsDict => "model_as_dict",
            Self::Iterator => "iterator",
            Self::IOPayload => "io_payload",
            Self::Encoded => "encoded",
            Self::Other => "other",
        }
    }
}

// ################################################################################################################################
// ################################################################################################################################

/// How the setter of the payload treats a value of a given type, decided once per type.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum TypeClass {
    /// A type with `__next__`, stored as it is for streamed responses.
    Iterator,

    /// A subclass of dict.
    Dict,

    /// A free-form message or a subclass of it.
    Message,

    /// One of the types that are stored as they are, other than the rows of SQL results.
    Direct,

    /// A model.
    Model,

    /// A type with a `to_dict` method.
    ToDict,

    /// A type with a `to_json` method.
    ToJson,

    /// A type that cannot be stored without an output declaration.
    Unsupported,
}

// ################################################################################################################################
// ################################################################################################################################
