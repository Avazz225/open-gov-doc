// Document actions that can be asked for from outside the preview (the tree
// and list context menu): the document is opened and its preview runs the
// action once - the export forms and the redaction dialog live there.
export type DocumentAction =
  | "download"
  | "export"
  // P102-S3 (ADR 0275): the PDF export with the annotations the user may see.
  | "exportWithAnnotations"
  | "xdomea"
  | "xjustiz"
  | "redact";
