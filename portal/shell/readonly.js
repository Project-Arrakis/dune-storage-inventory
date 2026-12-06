// The first script of the shell page, before the stand-in and before any editor script: it switches the editor's page code to its read-only mode.
// The editor reads this once, when its main script starts (portal/vendor/tau/app.js, "read-only mode"); the value must be exactly true. A file in the head, not an inline
// script: the content security policy blocks those. Nothing else is set here.
window.TAU_READ_ONLY = true;
