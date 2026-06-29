const API = window.location.origin;
const ROUTES = {
  dashboard: "/dashboard",
  consultation: "/consultation",
  workspace: "/workspace",
};

const STORAGE_KEYS = {
  activePatientId: "dpts_active_patient_id",
  theme: "dpts_theme",
  role: "dpts_role",
  sourceLang: "dpts_source_lang",
  targetLang: "dpts_target_lang",
};

const LANGUAGE_LABELS = {
  english: "English",
  kannada: "Kannada",
  malayalam: "Malayalam",
  hindi: "Hindi",
  tamil: "Tamil",
  telugu: "Telugu",
};

const LANG_BCP47 = {
  english: "en-IN",
  kannada: "kn-IN",
  malayalam: "ml-IN",
  hindi: "hi-IN",
  tamil: "ta-IN",
  telugu: "te-IN",
};

const DEFAULT_SOURCE_LANG = "english";
const DEFAULT_TARGET_LANG = "kannada";

const state = {
  patients: [],
  activePatientId: Number(localStorage.getItem(STORAGE_KEYS.activePatientId)) || null,
  activePatient: null,
  translations: [],
  role: getStoredRole(),
  sourceLang: getStoredLanguage(STORAGE_KEYS.sourceLang, DEFAULT_SOURCE_LANG),
  targetLang: getStoredLanguage(STORAGE_KEYS.targetLang, DEFAULT_TARGET_LANG),
  lastResult: null,
  listening: false,
  translating: false,
  speaking: false,
  patientSearch: "",
  conversationSearch: "",
  recognition: null,
  toastTimer: null,
  noteTimer: null,
  theme: localStorage.getItem(STORAGE_KEYS.theme) || "light",
};

const elements = {};
const currentPage = document.body.dataset.page || "dashboard";

document.addEventListener("DOMContentLoaded", () => {
  cacheElements();
  bindEvents();
  applyTheme(state.theme);
  hydrateLanguageMenus();
  if (elements.srcLang && elements.tgtLang) {
    handleLanguageSelection();
  } else {
    setRole(state.role, false);
  }
  initializeTextareas();
  updateCharacterCount();
  renderStatusChips();
  renderResult();
  renderPatients();
  renderActiveContext();
  renderChat();
  initializePage();
});

async function initializePage() {
  if (!getSpeechRecognitionCtor() && elements.micSupportText && elements.micBtn) {
    elements.micSupportText.hidden = false;
    elements.micBtn.disabled = true;
    elements.micBtn.textContent = "Mic unavailable";
  }

  if (elements.healthPill) {
    checkHealth();
    setInterval(checkHealth, 10000);
  }

  await loadPatients();

  if (state.activePatientId) {
    await selectPatient(state.activePatientId);
  } else {
    renderActiveContext();
    renderChat();
  }
}

function cacheElements() {
  [
    "patientForm",
    "patientCode",
    "patientName",
    "patientEmail",
    "savePatientBtn",
    "patientSearch",
    "patientCount",
    "sessionCount",
    "recentPatients",
    "patientList",
    "directorySummary",
    "dashboardActivePatient",
    "dashboardOpenWorkspaceBtn",
    "activePatientHint",
    "consultationSummary",
    "consultationBadge",
    "continueWorkspaceBtn",
    "workspaceTitle",
    "workspaceSubtitle",
    "sessionBadge",
    "healthPill",
    "healthText",
    "printReportBtn",
    "printNavBtn",
    "themeToggle",
    "themeToggleLabel",
    "roleDoctor",
    "rolePatient",
    "srcLang",
    "tgtLang",
    "swapLangBtn",
    "liveTranscript",
    "liveTranscriptText",
    "inputText",
    "charCount",
    "micBtn",
    "translateBtn",
    "clearBtn",
    "micSupportText",
    "resultPlaceholder",
    "resultBody",
    "resultText",
    "resultMeta",
    "speakBtn",
    "copyBtn",
    "doctorNotes",
    "notesStatus",
    "conversationSearch",
    "chatSummary",
    "chatHistory",
    "listeningStatus",
    "translatingStatus",
    "speakingStatus",
    "toast",
    "printSheet",
  ].forEach((id) => {
    elements[id] = document.getElementById(id);
  });
}

function bindEvents() {
  if (elements.patientForm) {
    elements.patientForm.addEventListener("submit", handlePortalSession);
  }

  if (elements.patientCode) {
    elements.patientCode.addEventListener("input", handlePatientCodeInput);
    elements.patientCode.addEventListener("blur", handlePatientCodeInput);
  }

  if (elements.patientSearch) {
    elements.patientSearch.addEventListener("input", debounce(() => {
      state.patientSearch = elements.patientSearch.value.trim();
      loadPatients(state.patientSearch);
    }, 250));
  }

  if (elements.roleDoctor) {
    elements.roleDoctor.addEventListener("click", () => setRole("doctor"));
  }

  if (elements.rolePatient) {
    elements.rolePatient.addEventListener("click", () => setRole("patient"));
  }

  if (elements.srcLang) {
    elements.srcLang.addEventListener("change", handleLanguageSelection);
  }

  if (elements.tgtLang) {
    elements.tgtLang.addEventListener("change", handleLanguageSelection);
  }

  if (elements.swapLangBtn) {
    elements.swapLangBtn.addEventListener("click", swapLanguages);
  }

  if (elements.inputText) {
    elements.inputText.addEventListener("input", () => {
      updateCharacterCount();
      autoResizeTextarea(elements.inputText);
    });
  }

  if (elements.translateBtn) {
    elements.translateBtn.addEventListener("click", handleTranslate);
  }

  if (elements.clearBtn) {
    elements.clearBtn.addEventListener("click", clearComposer);
  }

  if (elements.micBtn) {
    elements.micBtn.addEventListener("click", toggleMic);
  }

  if (elements.speakBtn) {
    elements.speakBtn.addEventListener("click", speakLatestResult);
  }

  if (elements.copyBtn) {
    elements.copyBtn.addEventListener("click", copyLatestResult);
  }

  if (elements.doctorNotes) {
    elements.doctorNotes.addEventListener("input", () => {
      autoResizeTextarea(elements.doctorNotes);
      handleNotesInput();
    });
  }

  if (elements.conversationSearch) {
    elements.conversationSearch.addEventListener("input", debounce(() => {
      state.conversationSearch = elements.conversationSearch.value.trim();
      loadTranslations(state.conversationSearch);
    }, 250));
  }

  if (elements.printReportBtn) {
    elements.printReportBtn.addEventListener("click", printPatientReport);
  }

  if (elements.printNavBtn) {
    elements.printNavBtn.addEventListener("click", printPatientReport);
  }

  if (elements.themeToggle) {
    elements.themeToggle.addEventListener("click", () => {
      applyTheme(document.body.dataset.theme === "light" ? "dark" : "light");
    });
  }

  if (elements.dashboardOpenWorkspaceBtn) {
    elements.dashboardOpenWorkspaceBtn.addEventListener("click", () => {
      if (!state.activePatientId) {
        showToast("Select a patient from the dashboard first.", true);
        return;
      }
      window.location.href = ROUTES.workspace;
    });
  }

  if (elements.continueWorkspaceBtn) {
    elements.continueWorkspaceBtn.addEventListener("click", () => {
      if (!state.activePatientId) {
        showToast("Start or resume a consultation before opening the workspace.", true);
        return;
      }
      window.location.href = ROUTES.workspace;
    });
  }

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && elements.translateBtn) {
      handleTranslate();
    }

    const isTextInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
    if (event.code === "Space" && !isTextInput && !event.repeat && elements.micBtn) {
      event.preventDefault();
      toggleMic();
    }
  });

  window.addEventListener("beforeunload", () => {
    if ("speechSynthesis" in window) {
      speechSynthesis.cancel();
    }
    stopListening(true);
  });
}

function hydrateLanguageMenus() {
  if (!elements.srcLang || !elements.tgtLang) {
    return;
  }

  const options = Object.entries(LANGUAGE_LABELS)
    .map(([value, label]) => `<option value="${value}">${label}</option>`)
    .join("");

  elements.srcLang.innerHTML = options;
  elements.tgtLang.innerHTML = options;

  const sourceValue = LANGUAGE_LABELS[state.sourceLang] ? state.sourceLang : DEFAULT_SOURCE_LANG;
  const targetValue = LANGUAGE_LABELS[state.targetLang] ? state.targetLang : DEFAULT_TARGET_LANG;

  elements.srcLang.value = sourceValue;
  elements.tgtLang.value = targetValue === sourceValue ? DEFAULT_TARGET_LANG : targetValue;
  persistLanguageSelection();
}

function initializeTextareas() {
  [elements.inputText, elements.doctorNotes].forEach((textarea) => {
    if (!textarea) {
      return;
    }
    autoResizeTextarea(textarea);
  });
}

function applyTheme(theme) {
  document.body.dataset.theme = theme;
  state.theme = theme;
  localStorage.setItem(STORAGE_KEYS.theme, theme);

  if (!elements.themeToggle || !elements.themeToggleLabel) {
    return;
  }

  const dark = theme === "dark";
  elements.themeToggle.setAttribute("aria-pressed", String(dark));
  elements.themeToggleLabel.textContent = dark ? "Light mode" : "Dark mode";
}

function setRole(role, syncLanguages = true) {
  state.role = role;
  localStorage.setItem(STORAGE_KEYS.role, role);

  if (elements.roleDoctor && elements.rolePatient) {
    const doctorMode = role === "doctor";
    elements.roleDoctor.classList.toggle("active", doctorMode);
    elements.rolePatient.classList.toggle("active", !doctorMode);
  }

  if (syncLanguages && elements.srcLang && elements.tgtLang) {
    const source = elements.srcLang.value;
    const target = elements.tgtLang.value;
    const preferredIndic = source !== "english" ? source : target !== "english" ? target : DEFAULT_TARGET_LANG;
    elements.srcLang.value = role === "doctor" ? "english" : preferredIndic;
    elements.tgtLang.value = role === "doctor" ? preferredIndic : "english";
    persistLanguageSelection();
  }

  if (state.listening) {
    stopListening(true);
  }
}

function handleLanguageSelection() {
  if (!elements.srcLang || !elements.tgtLang) {
    return;
  }

  if (elements.srcLang.value === elements.tgtLang.value) {
    const fallback = elements.srcLang.value === "english" ? DEFAULT_TARGET_LANG : "english";
    elements.tgtLang.value = fallback;
  }

  persistLanguageSelection();

  if (elements.srcLang.value === "english" && state.role !== "doctor") {
    setRole("doctor", false);
  } else if (elements.srcLang.value !== "english" && state.role !== "patient") {
    setRole("patient", false);
  }
}

function persistLanguageSelection() {
  if (!elements.srcLang || !elements.tgtLang) {
    return;
  }

  state.sourceLang = elements.srcLang.value;
  state.targetLang = elements.tgtLang.value;
  localStorage.setItem(STORAGE_KEYS.sourceLang, state.sourceLang);
  localStorage.setItem(STORAGE_KEYS.targetLang, state.targetLang);
}

function swapLanguages() {
  if (!elements.srcLang || !elements.tgtLang) {
    return;
  }

  const currentSource = elements.srcLang.value;
  elements.srcLang.value = elements.tgtLang.value;
  elements.tgtLang.value = currentSource;
  setRole(elements.srcLang.value === "english" ? "doctor" : "patient", false);
  persistLanguageSelection();
}

function handlePatientCodeInput() {
  if (!elements.patientCode) {
    return;
  }
  elements.patientCode.value = normalizePatientCode(elements.patientCode.value);
}

async function checkHealth() {
  if (!elements.healthPill || !elements.healthText) {
    return;
  }

  try {
    const options = typeof AbortSignal !== "undefined" && AbortSignal.timeout
      ? { signal: AbortSignal.timeout(2500) }
      : {};
    const response = await fetch(`${API}/health`, options);
    if (!response.ok) {
      throw new Error("Health check failed");
    }
    const data = await response.json();
    elements.healthPill.classList.remove("offline");
    elements.healthPill.classList.add("online");
    elements.healthText.textContent = `Online - ${String(data.device).toUpperCase()}`;
  } catch (_error) {
    elements.healthPill.classList.remove("online");
    elements.healthPill.classList.add("offline");
    elements.healthText.textContent = "Server offline";
  }
}

async function loadPatients(search = state.patientSearch) {
  const url = new URL(`${API}/patients`);
  if (search) {
    url.searchParams.set("search", search);
  }

  try {
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error("Unable to load patients");
    }

    const data = await response.json();
    state.patients = data.patients || [];

    if (
      !search
      && state.activePatientId
      && !state.patients.some((patient) => patient.id === state.activePatientId)
    ) {
      clearActivePatient();
    }

    renderPatients();
  } catch (error) {
    showToast(error.message || "Unable to load patients right now.", true);
  }
}

async function handlePortalSession(event) {
  event.preventDefault();

  const payload = {
    patient_code: normalizePatientCode(elements.patientCode?.value || ""),
    name: elements.patientName?.value.trim() || "",
    email: elements.patientEmail?.value.trim() || "",
  };

  if (!payload.patient_code) {
    showToast("Enter the patient ID before continuing.", true);
    elements.patientCode?.focus();
    return;
  }

  if (!payload.name) {
    showToast("Enter the patient name before continuing.", true);
    elements.patientName?.focus();
    return;
  }

  if (!payload.email) {
    showToast("Enter the patient email before continuing.", true);
    elements.patientEmail?.focus();
    return;
  }

  try {
    setButtonBusy(elements.savePatientBtn, "Opening portal...");

    const response = await fetch(`${API}/portal/session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const errorPayload = await safeJson(response);
      throw new Error(errorPayload.detail || "Patient portal could not be opened");
    }

    const data = await response.json();
    await loadPatients();
    await selectPatient(data.patient.id, false);
    showToast(data.created ? `Started session for ${data.patient.name}.` : `Resumed session for ${data.patient.name}.`);
    window.location.href = ROUTES.workspace;
  } catch (error) {
    showToast(error.message || "Unable to open the patient portal.", true);
  } finally {
    resetButtonBusy(elements.savePatientBtn, "Enter Translation Portal");
  }
}

async function selectPatient(patientId, loadConversation = currentPage === "workspace") {
  if (!patientId) {
    return false;
  }

  try {
    clearTimeout(state.noteTimer);

    const response = await fetch(`${API}/patients/${patientId}`);
    if (!response.ok) {
      throw new Error("Patient could not be loaded");
    }

    const data = await response.json();
    state.activePatient = data.patient;
    state.activePatientId = data.patient.id;
    localStorage.setItem(STORAGE_KEYS.activePatientId, String(data.patient.id));

    prefillPortalForm(data.patient);

    if (elements.doctorNotes) {
      elements.doctorNotes.value = data.patient.notes || "";
      autoResizeTextarea(elements.doctorNotes);
    }

    setNotesStatus("Saved");
    renderPatients();
    renderActiveContext();

    if (loadConversation) {
      await loadTranslations(state.conversationSearch);
    }

    return true;
  } catch (error) {
    showToast(error.message || "Unable to open this patient session.", true);
    return false;
  }
}

async function openWorkspaceForPatient(patientId) {
  const opened = await selectPatient(patientId, false);
  if (opened) {
    window.location.href = ROUTES.workspace;
  }
}

function clearActivePatient() {
  state.activePatient = null;
  state.activePatientId = null;
  state.translations = [];
  localStorage.removeItem(STORAGE_KEYS.activePatientId);
  prefillPortalForm(null);

  if (elements.doctorNotes) {
    elements.doctorNotes.value = "";
    autoResizeTextarea(elements.doctorNotes);
  }

  renderActiveContext();
  renderChat();
}

function prefillPortalForm(patient) {
  if (!elements.patientCode || !elements.patientName || !elements.patientEmail) {
    return;
  }

  elements.patientCode.value = patient?.patient_code || "";
  elements.patientName.value = patient?.name || "";
  elements.patientEmail.value = patient?.email || "";
}

function renderPatients() {
  if (elements.patientCount) {
    elements.patientCount.textContent = String(state.patients.length);
  }

  if (elements.sessionCount) {
    const sessions = state.patients.reduce((sum, patient) => sum + Number(patient.translation_count || 0), 0);
    elements.sessionCount.textContent = String(sessions);
  }

  renderDashboardState();
  renderConsultationState();

  if (!elements.patientList || !elements.recentPatients || !elements.directorySummary) {
    return;
  }

  if (!state.patients.length) {
    elements.directorySummary.textContent = "No patient records yet. Start a new consultation to create the first session.";
    elements.recentPatients.innerHTML = `<div class="empty-state">Recent patient sessions will appear here after the first consultation is created.</div>`;
    elements.patientList.innerHTML = `<div class="empty-state">Search results and saved patient sessions will appear here.</div>`;
    return;
  }

  elements.directorySummary.textContent = state.patientSearch
    ? `Showing matches for "${state.patientSearch}".`
    : "Select a patient to reopen the translation workspace with the correct record.";

  const recent = state.patients.slice(0, 5);
  elements.recentPatients.innerHTML = recent
    .map((patient) => `
      <button class="recent-chip ${patient.id === state.activePatientId ? "active" : ""}" type="button" data-patient-id="${patient.id}">
        ${escapeHtml(patient.patient_code)}
      </button>
    `)
    .join("");

  elements.recentPatients.querySelectorAll("[data-patient-id]").forEach((button) => {
    button.addEventListener("click", () => openWorkspaceForPatient(Number(button.dataset.patientId)));
  });

  elements.patientList.innerHTML = state.patients
    .map((patient) => `
      <button class="patient-card ${patient.id === state.activePatientId ? "active" : ""}" type="button" data-patient-id="${patient.id}">
        <div class="patient-topline">
          <div>
            <p class="patient-name">${escapeHtml(patient.name)}</p>
            <div class="patient-meta">
              <span>ID ${escapeHtml(patient.patient_code || "N/A")}</span>
              <span>${escapeHtml(patient.email || "No email added")}</span>
            </div>
          </div>
          <span class="patient-badge">${patient.translation_count || 0} records</span>
        </div>
        <div class="patient-foot">
          <span>${patient.last_translation_at ? `Last session ${formatRelativeTime(patient.last_translation_at)}` : "No translations yet"}</span>
        </div>
      </button>
    `)
    .join("");

  elements.patientList.querySelectorAll("[data-patient-id]").forEach((button) => {
    button.addEventListener("click", () => openWorkspaceForPatient(Number(button.dataset.patientId)));
  });
}

function renderDashboardState() {
  if (!elements.dashboardActivePatient || !elements.dashboardOpenWorkspaceBtn) {
    return;
  }

  const hasActivePatient = Boolean(state.activePatient);
  elements.dashboardOpenWorkspaceBtn.disabled = !hasActivePatient;

  if (!hasActivePatient) {
    elements.dashboardActivePatient.innerHTML = "No patient session is active yet. Start a new consultation or select a saved patient below.";
    return;
  }

  const patient = state.activePatient;
  const chips = [
    `Patient ID ${patient.patient_code}`,
    patient.email || "Email not added",
    `${patient.translation_count || 0} saved record${Number(patient.translation_count || 0) === 1 ? "" : "s"}`,
    patient.last_translation_at ? `Last translation ${formatRelativeTime(patient.last_translation_at)}` : "Ready for first translation",
  ];

  elements.dashboardActivePatient.innerHTML = `
    <div class="summary-inline">
      <strong>${escapeHtml(patient.name)}</strong>
      <span>Resume this patient directly from the dashboard or continue to the live workspace.</span>
    </div>
    <div class="summary-chip-row">
      ${chips.map((chip) => `<span class="tag">${escapeHtml(chip)}</span>`).join("")}
    </div>
  `;
}

function renderConsultationState() {
  if (elements.consultationBadge) {
    elements.consultationBadge.textContent = state.activePatient
      ? `Active: ${state.activePatient.patient_code}`
      : "No active patient";
  }

  if (elements.continueWorkspaceBtn) {
    elements.continueWorkspaceBtn.disabled = !state.activePatient;
  }

  if (elements.activePatientHint) {
    elements.activePatientHint.innerHTML = state.activePatient
      ? `
        <div class="summary-inline">
          <strong>${escapeHtml(state.activePatient.name)}</strong>
          <span>Active session is ready. You can continue straight into translation or update the details above to switch patients.</span>
        </div>
        <div class="summary-chip-row">
          <span class="tag">Patient ID ${escapeHtml(state.activePatient.patient_code)}</span>
          <span class="tag">${escapeHtml(state.activePatient.email || "Email not added")}</span>
        </div>
      `
      : "No active patient session selected yet.";
  }

  if (elements.consultationSummary) {
    elements.consultationSummary.textContent = state.activePatient
      ? "You can continue to the workspace now, or edit the intake fields to resume a different patient."
      : "Once the intake form is submitted, the translation workspace will open with that patient session loaded.";
  }
}

function renderActiveContext() {
  renderDashboardState();
  renderConsultationState();
  renderWorkspaceState();
}

function renderWorkspaceState() {
  const hasActivePatient = Boolean(state.activePatient);

  if (elements.printReportBtn) {
    elements.printReportBtn.disabled = !hasActivePatient;
  }

  if (elements.printNavBtn) {
    elements.printNavBtn.disabled = !hasActivePatient;
  }

  if (!elements.workspaceTitle || !elements.workspaceSubtitle || !elements.sessionBadge) {
    return;
  }

  if (!hasActivePatient) {
    elements.workspaceTitle.textContent = "Translation workspace locked";
    elements.workspaceSubtitle.textContent = "Start or resume a patient session from the consultation page to keep translations tied to the right record.";
    elements.sessionBadge.textContent = "No patient selected";

    if (elements.doctorNotes) {
      elements.doctorNotes.value = "";
      autoResizeTextarea(elements.doctorNotes);
    }

    setNotesStatus("No session");
    return;
  }

  const patient = state.activePatient;
  const details = [
    `Patient ID ${patient.patient_code}`,
    patient.email || "Email not added",
    patient.last_translation_at ? `Last translation ${formatRelativeTime(patient.last_translation_at)}` : "New session",
  ];

  elements.workspaceTitle.textContent = patient.name;
  elements.workspaceSubtitle.textContent = details.join(" - ");
  elements.sessionBadge.textContent = patient.patient_code;
}

async function loadTranslations(search = "") {
  if (!elements.chatHistory || !elements.chatSummary) {
    return;
  }

  if (!state.activePatientId) {
    state.translations = [];
    renderChat();
    return;
  }

  const url = new URL(`${API}/patients/${state.activePatientId}/translations`);
  if (search) {
    url.searchParams.set("search", search);
  }

  try {
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error("Conversation history could not be loaded");
    }

    const data = await response.json();
    state.translations = data.translations || [];
    renderChat();
  } catch (error) {
    showToast(error.message || "Unable to load this conversation.", true);
  }
}

function renderChat() {
  if (!elements.chatHistory || !elements.chatSummary) {
    return;
  }

  if (!state.activePatient) {
    elements.chatSummary.textContent = "Open a patient session from the consultation page to view saved translations.";
    elements.chatHistory.innerHTML = `
      <div class="empty-state">
        Once a patient is active, each translated exchange will appear here with language direction, latency, and timestamp.
      </div>
    `;
    return;
  }

  if (!state.translations.length) {
    elements.chatSummary.textContent = `${state.activePatient.name} has no saved translations yet.`;
    elements.chatHistory.innerHTML = `
      <div class="empty-state">
        Use the controls on the left to translate. Each result will be stored automatically for this patient.
      </div>
    `;
    return;
  }

  elements.chatSummary.textContent = `${state.translations.length} saved translation record${state.translations.length === 1 ? "" : "s"} for ${state.activePatient.name}.`;
  elements.chatHistory.innerHTML = state.translations
    .map((entry) => {
      const roleLabel = entry.speaker_role === "patient" ? "Patient speaking" : "Doctor speaking";
      return `
        <article class="chat-entry ${escapeHtml(entry.speaker_role || "doctor")}">
          <div class="chat-entry-role">${roleLabel}</div>
          <div class="bubble-row">
            <div class="bubble original">
              <strong>Original</strong>
              <p>${escapeHtml(entry.original_text)}</p>
            </div>
            <div class="bubble translated">
              <strong>Translated</strong>
              <p>${escapeHtml(entry.translated_text)}</p>
            </div>
          </div>
          <div class="chat-meta">
            <span class="tag">Detected: ${escapeHtml(titleCase(entry.detected_language))}</span>
            <span class="tag">${escapeHtml(titleCase(entry.source_lang))} to ${escapeHtml(titleCase(entry.target_lang))}</span>
            <span class="tag">${Math.round(Number(entry.latency_ms || 0))} ms</span>
            <span class="tag">${formatDateTime(entry.created_at)}</span>
          </div>
        </article>
      `;
    })
    .join("");
}

function updateCharacterCount() {
  if (!elements.inputText || !elements.charCount) {
    return;
  }

  const count = elements.inputText.value.length;
  elements.charCount.textContent = `${count} character${count === 1 ? "" : "s"}`;
}

function clearComposer() {
  if (!elements.inputText) {
    return;
  }

  elements.inputText.value = "";
  autoResizeTextarea(elements.inputText);
  updateCharacterCount();
  elements.inputText.focus();
}

async function handleTranslate() {
  if (!elements.inputText || !elements.srcLang || !elements.tgtLang) {
    return;
  }

  const text = elements.inputText.value.trim();
  const src = elements.srcLang.value;
  const tgt = elements.tgtLang.value;

  if (!state.activePatientId) {
    showToast("Open a patient session before translating.", true);
    return;
  }

  if (!text) {
    showToast("Enter speech or text to translate.", true);
    elements.inputText.focus();
    return;
  }

  if (src === tgt) {
    showToast("Source and target languages must be different.", true);
    return;
  }

  setTranslatingState(true);

  try {
    const response = await fetch(`${API}/translate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source_lang: src, target_lang: tgt }),
    });

    if (!response.ok) {
      const payload = await safeJson(response);
      throw new Error(payload.detail || "Translation failed");
    }

    const data = await response.json();
    const savedEntry = await saveTranslationEntry({
      original_text: text,
      detected_language: src,
      source_lang: src,
      target_lang: tgt,
      translated_text: data.translated_text,
      latency_ms: data.latency_ms,
      speaker_role: state.role,
    });

    state.lastResult = {
      text: data.translated_text,
      source_lang: src,
      target_lang: tgt,
      latency_ms: data.latency_ms,
      created_at: savedEntry?.created_at || new Date().toISOString(),
    };

    renderResult();
    await loadTranslations(state.conversationSearch);
    await loadPatients(state.patientSearch);
    await refreshActivePatient();
    speakLatestResult();
    showToast("Translation saved to this patient session.");
  } catch (error) {
    const message = error.message && error.message.includes("fetch")
      ? "Cannot reach the translation server. Start it with python server.py"
      : error.message || "Translation could not be completed.";
    showToast(message, true);
  } finally {
    setTranslatingState(false);
  }
}

async function saveTranslationEntry(payload) {
  const response = await fetch(`${API}/patients/${state.activePatientId}/translations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error("Translation finished but could not be stored for this patient.");
  }

  const data = await response.json();
  return data.translation;
}

function renderResult() {
  if (!elements.resultPlaceholder || !elements.resultBody || !elements.speakBtn || !elements.copyBtn) {
    return;
  }

  if (!state.lastResult) {
    elements.resultPlaceholder.hidden = false;
    elements.resultBody.hidden = true;
    elements.speakBtn.disabled = true;
    elements.copyBtn.disabled = true;
    return;
  }

  elements.resultPlaceholder.hidden = true;
  elements.resultBody.hidden = false;

  if (elements.resultText) {
    elements.resultText.textContent = state.lastResult.text;
  }

  if (elements.resultMeta) {
    elements.resultMeta.textContent = `${titleCase(state.lastResult.source_lang)} to ${titleCase(state.lastResult.target_lang)} - ${Math.round(Number(state.lastResult.latency_ms || 0))} ms - ${formatDateTime(state.lastResult.created_at)}`;
  }

  elements.speakBtn.disabled = false;
  elements.copyBtn.disabled = false;
}

async function refreshActivePatient() {
  if (!state.activePatientId) {
    return;
  }

  const response = await fetch(`${API}/patients/${state.activePatientId}`);
  if (!response.ok) {
    clearActivePatient();
    return;
  }

  const data = await response.json();
  state.activePatient = data.patient;
  prefillPortalForm(data.patient);
  renderActiveContext();

  if (elements.doctorNotes) {
    elements.doctorNotes.value = data.patient.notes || "";
    autoResizeTextarea(elements.doctorNotes);
  }
}

function handleNotesInput() {
  if (!state.activePatientId) {
    setNotesStatus("Select a patient", "error");
    return;
  }

  const patientId = state.activePatientId;
  const notes = elements.doctorNotes?.value || "";
  setNotesStatus("Saving...", "saving");
  clearTimeout(state.noteTimer);

  state.noteTimer = setTimeout(async () => {
    try {
      const response = await fetch(`${API}/patients/${patientId}/notes`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes }),
      });

      if (!response.ok) {
        throw new Error("Notes could not be saved");
      }

      const data = await response.json();
      await loadPatients(state.patientSearch);

      if (state.activePatientId === patientId) {
        state.activePatient = data.patient;
        prefillPortalForm(data.patient);
        setNotesStatus("Saved");
        renderActiveContext();
      }
    } catch (error) {
      setNotesStatus("Save failed", "error");
      showToast(error.message || "Notes could not be saved.", true);
    }
  }, 450);
}

function setNotesStatus(text, mode = "") {
  if (!elements.notesStatus) {
    return;
  }

  elements.notesStatus.textContent = text;
  elements.notesStatus.className = "save-indicator";
  if (mode) {
    elements.notesStatus.classList.add(mode);
  }
}

function getSpeechRecognitionCtor() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function buildRecognition() {
  const SpeechRecognition = getSpeechRecognitionCtor();
  if (!SpeechRecognition || !elements.srcLang || !elements.micBtn || !elements.liveTranscript || !elements.liveTranscriptText) {
    return null;
  }

  const recognition = new SpeechRecognition();
  recognition.lang = LANG_BCP47[elements.srcLang.value] || "en-IN";
  recognition.continuous = false;
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;

  recognition.onstart = () => {
    state.listening = true;
    elements.micBtn.classList.add("active");
    elements.micBtn.textContent = "Stop mic";
    elements.liveTranscript.hidden = false;
    elements.liveTranscriptText.textContent = "Listening for live speech...";
    renderStatusChips();
  };

  recognition.onresult = (event) => {
    let interim = "";
    let finalText = "";

    for (const result of event.results) {
      if (result.isFinal) {
        finalText += result[0].transcript;
      } else {
        interim += result[0].transcript;
      }
    }

    elements.liveTranscriptText.textContent = interim || finalText || "Listening for live speech...";
    if (finalText && elements.inputText) {
      elements.inputText.value = finalText.trim();
      autoResizeTextarea(elements.inputText);
      updateCharacterCount();
    }
  };

  recognition.onerror = (event) => {
    stopListening(false);
    if (!["aborted", "no-speech"].includes(event.error)) {
      showToast(`Microphone error: ${event.error}`, true);
    }
  };

  recognition.onend = () => {
    const capturedText = elements.inputText?.value.trim() || "";
    stopListening(false);
    if (capturedText) {
      handleTranslate();
    }
  };

  return recognition;
}

function toggleMic() {
  if (state.listening) {
    stopListening(true);
    return;
  }

  const recognition = buildRecognition();
  if (!recognition) {
    showToast("Speech recognition is not available in this browser.", true);
    return;
  }

  state.recognition = recognition;
  try {
    recognition.start();
  } catch (_error) {
    showToast("Microphone is already active.", true);
  }
}

function stopListening(abort = false) {
  state.listening = false;

  if (elements.micBtn) {
    elements.micBtn.classList.remove("active");
    elements.micBtn.textContent = elements.micBtn.disabled ? "Mic unavailable" : "Start mic";
  }

  if (elements.liveTranscript) {
    elements.liveTranscript.hidden = true;
  }

  if (elements.liveTranscriptText) {
    elements.liveTranscriptText.textContent = "Listening";
  }

  renderStatusChips();

  if (state.recognition) {
    if (abort) {
      state.recognition.abort();
    }
    state.recognition = null;
  }
}

function setTranslatingState(active) {
  state.translating = active;

  if (elements.translateBtn) {
    elements.translateBtn.disabled = active;
    elements.translateBtn.textContent = active ? "Translating..." : "Translate for patient";
  }

  renderStatusChips();
}

function renderStatusChips() {
  if (elements.listeningStatus) {
    elements.listeningStatus.classList.toggle("active", state.listening);
  }

  if (elements.translatingStatus) {
    elements.translatingStatus.classList.toggle("active", state.translating);
  }

  if (elements.speakingStatus) {
    elements.speakingStatus.classList.toggle("speaking-active", state.speaking);
  }
}

function speakLatestResult() {
  if (!state.lastResult?.text) {
    return;
  }

  if (!("speechSynthesis" in window)) {
    showToast("Speech output is not available in this browser.", true);
    return;
  }

  const utterance = new SpeechSynthesisUtterance(state.lastResult.text);
  utterance.lang = LANG_BCP47[state.lastResult.target_lang] || "en-IN";
  utterance.rate = 0.92;

  utterance.onstart = () => {
    state.speaking = true;
    renderStatusChips();
  };

  utterance.onend = () => {
    state.speaking = false;
    renderStatusChips();
  };

  utterance.onerror = () => {
    state.speaking = false;
    renderStatusChips();
  };

  speechSynthesis.cancel();
  speechSynthesis.speak(utterance);
}

async function copyLatestResult() {
  if (!state.lastResult?.text) {
    return;
  }

  try {
    await navigator.clipboard.writeText(state.lastResult.text);
    showToast("Latest translation copied.");
  } catch (_error) {
    showToast("Copy is not available in this browser.", true);
  }
}

async function printPatientReport() {
  if (!state.activePatient) {
    showToast("Select a patient before printing a report.", true);
    return;
  }

  let entries = state.translations;

  try {
    const response = await fetch(`${API}/patients/${state.activePatientId}/translations`);
    if (response.ok) {
      const data = await response.json();
      entries = data.translations || [];
    }
  } catch (_error) {
    // Fall back to the currently loaded list if refetching fails.
  }

  const patient = state.activePatient;
  const noteText = elements.doctorNotes?.value.trim() || patient.notes || "No doctor notes added.";
  const conversationHtml = entries.length
    ? entries.map((entry, index) => `
        <div class="print-entry">
          <p><strong>Record</strong> ${index + 1}</p>
          <p><strong>Timestamp</strong> ${escapeHtml(formatDateTime(entry.created_at))}</p>
          <p><strong>Detected Language</strong> ${escapeHtml(titleCase(entry.detected_language))}</p>
          <p><strong>Direction</strong> ${escapeHtml(titleCase(entry.source_lang))} to ${escapeHtml(titleCase(entry.target_lang))}</p>
          <p><strong>Original</strong> ${escapeHtml(entry.original_text)}</p>
          <p><strong>Translated</strong> ${escapeHtml(entry.translated_text)}</p>
        </div>
      `).join("")
    : `<div class="print-entry"><p>No translations are stored for this patient yet.</p></div>`;

  if (!elements.printSheet) {
    return;
  }

  elements.printSheet.innerHTML = `
    <div class="print-header">
      <div>
        <p class="eyebrow">Hospital Translation Report</p>
        <h1>Doctor-Patient Translation System</h1>
        <p class="print-meta">Generated on ${escapeHtml(formatDateTime(new Date().toISOString()))}</p>
      </div>
      <div>
        <p class="eyebrow">Patient Session</p>
        <strong>${escapeHtml(patient.name)}</strong>
      </div>
    </div>

    <section class="print-section">
      <h2>Patient Details</h2>
      <div class="print-patient-grid">
        <div><strong>Patient ID</strong><div>${escapeHtml(patient.patient_code || "Not provided")}</div></div>
        <div><strong>Name</strong><div>${escapeHtml(patient.name)}</div></div>
        <div><strong>Email</strong><div>${escapeHtml(patient.email || "Not provided")}</div></div>
        <div><strong>Total Records</strong><div>${entries.length}</div></div>
      </div>
    </section>

    <section class="print-section">
      <h2>Doctor Notes</h2>
      <div class="print-note-box">${escapeHtml(noteText).replace(/\n/g, "<br>")}</div>
    </section>

    <section class="print-section">
      <h2>Translation Conversation History</h2>
      ${conversationHtml}
    </section>
  `;

  window.print();
}

function setButtonBusy(button, label) {
  if (!button) {
    return;
  }

  button.disabled = true;
  button.dataset.originalLabel = button.textContent;
  button.textContent = label;
}

function resetButtonBusy(button, fallbackLabel) {
  if (!button) {
    return;
  }

  button.disabled = false;
  button.textContent = button.dataset.originalLabel || fallbackLabel;
  delete button.dataset.originalLabel;
}

function autoResizeTextarea(textarea) {
  if (!textarea) {
    return;
  }

  textarea.style.height = "auto";
  textarea.style.height = `${Math.min(textarea.scrollHeight, 460)}px`;
}

function showToast(message, isError = false) {
  if (!elements.toast) {
    return;
  }

  clearTimeout(state.toastTimer);
  elements.toast.textContent = message;
  elements.toast.style.background = isError ? "rgba(127, 29, 29, 0.96)" : "rgba(12, 24, 21, 0.95)";
  elements.toast.classList.add("visible");
  state.toastTimer = setTimeout(() => {
    elements.toast.classList.remove("visible");
  }, 2600);
}

function getStoredRole() {
  const value = localStorage.getItem(STORAGE_KEYS.role);
  return value === "patient" ? "patient" : "doctor";
}

function getStoredLanguage(key, fallback) {
  const value = localStorage.getItem(key);
  return LANGUAGE_LABELS[value] ? value : fallback;
}

function normalizePatientCode(value) {
  return String(value || "")
    .trim()
    .replace(/\s+/g, " ")
    .toUpperCase();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatRelativeTime(value) {
  const diff = Date.now() - new Date(value).getTime();
  const minutes = Math.floor(diff / 60000);

  if (minutes < 1) {
    return "just now";
  }
  if (minutes < 60) {
    return `${minutes}m ago`;
  }

  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return `${hours}h ago`;
  }

  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

function formatDateTime(value) {
  try {
    return new Intl.DateTimeFormat("en-IN", {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch (_error) {
    return value;
  }
}

function titleCase(value) {
  return String(value || "")
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function safeJson(response) {
  return response.json().catch(() => ({}));
}

function debounce(fn, delay) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}
