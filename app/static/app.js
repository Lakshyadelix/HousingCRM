// Small progressive enhancements, kept in a file (not inline) so the
// Content-Security-Policy can forbid inline scripts entirely.

// <form data-confirm="Are you sure?">: ask before submitting.
document.addEventListener("submit", (event) => {
  const message = event.target.dataset && event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});

// <select data-autosubmit>: submit the form as soon as the choice changes.
document.addEventListener("change", (event) => {
  if (event.target.matches && event.target.matches("select[data-autosubmit]")) event.target.form.submit();
});
