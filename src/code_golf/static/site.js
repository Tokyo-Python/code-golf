const editor = document.querySelector("[data-editor]");
if (editor) {
  const source = editor.querySelector("textarea");
  const count = editor.querySelector("[data-byte-count]");
  const button = editor.querySelector("[data-submit]");
  const restore = editor.querySelector("[data-restore-best]");
  const errorDialog = document.querySelector("[data-submission-error]");
  const { challengeRevision, draftOwner } = editor.dataset;
  const draftPrefix = `code-golf:draft:${draftOwner}:`;
  const draftKey = draftPrefix + challengeRevision;
  const encoder = new TextEncoder();
  const updateCount = () => {
    const bytes = encoder.encode(source.value).length;
    count.value = `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  };
  const saveDraft = () => {
    try {
      if (!errorDialog && source.value === source.defaultValue) {
        sessionStorage.removeItem(draftKey);
      } else {
        sessionStorage.setItem(draftKey, source.value);
      }
    } catch {
      // Keep the editor usable when browser storage is unavailable.
    }
  };
  if (!errorDialog) {
    try {
      const resume = editor.hasAttribute("data-resume-draft");
      const guestPrefix = "code-golf:draft:guest:";
      const guestDraftKey = guestPrefix + challengeRevision;
      const guestDraft = resume ? sessionStorage.getItem(guestDraftKey) : null;
      const draft = guestDraft ?? sessionStorage.getItem(draftKey);
      if (draft !== null) source.value = draft;
      if (resume) {
        for (const key of Object.keys(sessionStorage)) {
          if (key.startsWith(guestPrefix)) {
            const revision = key.slice(guestPrefix.length);
            sessionStorage.setItem(draftPrefix + revision, sessionStorage.getItem(key));
            sessionStorage.removeItem(key);
          }
        }
      }
      if (source.value === source.defaultValue) sessionStorage.removeItem(draftKey);
    } catch {
      // The server-rendered editor is available without browser storage.
    }
  }
  source.addEventListener("input", () => {
    updateCount();
    saveDraft();
  });
  updateCount();
  restore?.addEventListener("click", () => {
    source.value = JSON.parse(restore.dataset.restoreBest);
    updateCount();
    saveDraft();
    source.focus();
  });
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
      saveDraft();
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
