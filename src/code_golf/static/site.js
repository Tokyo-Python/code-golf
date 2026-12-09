const editor = document.querySelector("[data-editor]");
if (editor) {
  const source = editor.querySelector("textarea");
  const count = editor.querySelector("[data-byte-count]");
  const button = editor.querySelector("[data-submit]");
  const restore = editor.querySelector("[data-restore-best]");
  const encoder = new TextEncoder();
  const updateCount = () => {
    const bytes = encoder.encode(source.value).length;
    count.value = `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  };
  source.addEventListener("input", updateCount);
  updateCount();
  restore?.addEventListener("click", () => {
    source.value = JSON.parse(restore.dataset.restoreBest);
    updateCount();
    source.focus();
  });
  const errorDialog = document.querySelector("[data-submission-error]");
  if (errorDialog?.showModal) {
    const viewError = editor.querySelector("[data-view-error]");
    errorDialog.addEventListener("close", () => source.focus());
    viewError.addEventListener("click", () => errorDialog.showModal());
    errorDialog.showModal();
    editor.querySelector("[data-error-fallback]").hidden = true;
    viewError.hidden = false;
  }
  if (button) {
    const originalLabel = button.innerHTML;
    editor.addEventListener("submit", () => {
      button.disabled = true;
      button.textContent = "Judging…";
    });
    window.addEventListener("pageshow", () => {
      button.disabled = false;
      button.innerHTML = originalLabel;
      updateCount();
    });
  }
}
