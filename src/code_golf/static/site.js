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
