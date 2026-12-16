const uuidPattern = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;

export function passageSource(passage, jobId) {
  if (passage.kind === "decision") return { kind: "decision" };
  if (
    passage.kind === "run_event" &&
    passage.job_id === jobId &&
    uuidPattern.test(passage.job_id ?? "") &&
    Number.isSafeInteger(passage.event_id) &&
    passage.event_id > 0
  )
    return { kind: "run_event", jobId, eventId: passage.event_id };
  return null;
}

export function passageStatus(mode, count) {
  const match = count
    ? `${count} suggested ${count === 1 ? "passage" : "passages"}. Verify against the source.`
    : "No relevant passage found in this receipt’s available evidence.";
  return mode === "lexical_fallback"
    ? `Ranking unavailable. Keyword matches only. ${match}`
    : mode === "lexical"
      ? `Keyword search. ${match}`
      : mode === "reranked"
        ? `Model reordered keyword matches. ${match}`
        : `Ranking mode unavailable. ${match}`;
}

function el(tag, text = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

export function createPassagesView({
  api,
  scheduleId,
  entry,
  decision,
  openRun,
}) {
  const section = el("section");
  section.className = "receipt-passages";
  const heading = el("h4", "Passages to verify");
  const help = el(
    "p",
    "Searches this receipt and its linked run events only. Suggestions do not confirm a claim.",
  );
  const form = el("form");
  const label = el("label", "Search receipt evidence");
  const input = el("input");
  input.type = "search";
  input.required = true;
  input.minLength = 2;
  input.maxLength = 160;
  input.autocomplete = "off";
  label.append(input);
  const submit = el("button", "Find passages");
  submit.type = "submit";
  submit.className = "secondary-button";
  const keywordRetry = el("button", "Retry using keywords only");
  keywordRetry.type = "button";
  keywordRetry.className = "secondary-button";
  keywordRetry.hidden = true;
  const status = el("p");
  status.setAttribute("role", "status");
  const hits = el("ol");
  const navigationStatus = el("p");
  navigationStatus.setAttribute("role", "status");
  form.append(label, submit, keywordRetry);
  section.append(heading, help, form, status, hits, navigationStatus);
  let generation = 0;
  let navigationRequest = 0;
  let retryQuery = null;
  input.addEventListener("input", () => {
    generation++;
    retryQuery = null;
    keywordRetry.hidden = true;
    keywordRetry.removeAttribute("aria-disabled");
    submit.disabled = false;
    status.textContent = "";
    navigationStatus.textContent = "";
    hits.replaceChildren();
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    retryQuery = null;
    keywordRetry.hidden = true;
    search(input.value.trim(), false);
  });
  keywordRetry.addEventListener("click", () => {
    if (
      retryQuery !== null &&
      keywordRetry.getAttribute("aria-disabled") !== "true"
    )
      search(retryQuery, true);
  });

  async function search(query, keywordOnly) {
    const sequence = ++generation;
    navigationStatus.textContent = "";
    if (query.length < 2 || query.length > 160) {
      status.textContent = "Enter 2 to 160 characters.";
      return;
    }
    submit.disabled = true;
    keywordRetry.setAttribute("aria-disabled", "true");
    if (!keywordOnly) hits.replaceChildren();
    status.textContent = "Searching receipt evidence…";
    try {
      const response = await api(
        `/api/schedules/${encodeURIComponent(scheduleId)}/passages`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            scheduled_for: entry.scheduled_for,
            query,
            ...(keywordOnly ? { keyword_only: true } : {}),
          }),
        },
      );
      if (!response.ok) throw new Error("Search unavailable");
      const { mode, passages } = await response.json();
      if (sequence !== generation || !section.isConnected) return;
      if (
        !["lexical", "lexical_fallback", "reranked"].includes(mode) ||
        (keywordOnly && mode !== "lexical")
      )
        throw new Error("Unexpected ranking mode");
      const visible = passages
        .map((passage) => [passage, passageSource(passage, entry.job_id)])
        .filter(([, source]) => source)
        .slice(0, 3);
      // Move focus before hiding a control used by keyboard operators.
      if (keywordOnly && document.activeElement === keywordRetry) input.focus();
      retryQuery = mode === "reranked" ? query : null;
      keywordRetry.hidden = retryQuery === null;
      hits.replaceChildren();
      for (const [passage, source] of visible) {
        const item = el("li");
        const jump = el(
          "button",
          source.kind === "decision"
            ? "Open receipt decision"
            : "Open run event",
        );
        jump.type = "button";
        jump.className = "text-button";
        jump.addEventListener("click", async () => {
          const request = ++navigationRequest;
          const searchAtClick = generation;
          navigationStatus.textContent = "";
          if (source.kind === "decision") {
            decision.focus();
            return;
          }
          let opened = false;
          try {
            opened = await openRun(source.jobId, source.eventId);
          } catch {
            // A navigation error does not invalidate the cited passage.
          }
          if (
            !opened &&
            request === navigationRequest &&
            searchAtClick === generation &&
            section.isConnected
          )
            navigationStatus.textContent = `Could not open event #${source.eventId} in Jobs. The receipt citation is still shown.`;
        });
        item.append(el("strong", passage.title), el("p", passage.text), jump);
        hits.append(item);
      }
      status.textContent = passageStatus(mode, visible.length);
    } catch {
      if (sequence === generation && section.isConnected)
        status.textContent = keywordOnly
          ? "Keyword retry unavailable. The previous suggestions are unchanged."
          : "Passage search unavailable. Try again.";
    } finally {
      if (sequence === generation && section.isConnected) {
        submit.disabled = false;
        keywordRetry.removeAttribute("aria-disabled");
      }
    }
  }
  return section;
}
