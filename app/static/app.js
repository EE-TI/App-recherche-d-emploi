const $ = (id) => document.getElementById(id);
const lines = (v) => v.split("\n").map((s) => s.trim()).filter(Boolean);
const num = (v) => (v === "" ? null : Number(v));
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
};

const STATUSES = {
  a_postuler: "À postuler",
  postule: "Postulé",
  entrevue: "Entrevue",
  offre_recue: "Offre reçue",
  refus: "Refus",
};

let savedKeys = new Set();
let hosted = false;
let engine = { ia: "aucune", ia_libelle: "sans IA" };
let cvKept = false;
const ENGINE_TEXT = {
  aucune: "sans IA, sur votre ordinateur (rien n'est envoyé)",
  locale: "IA locale, sur votre ordinateur (rien n'est envoyé)",
  claude: "Claude (le texte est envoyé à Anthropic)",
};

async function api(path, options = {}) {
  const init = { ...options };
  if (options.json !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(options.json);
  }
  const resp = await fetch(path, init);
  let body = null;
  try {
    body = await resp.json();
  } catch {
    /* réponse vide */
  }
  if (resp.status === 401 && hosted && !path.startsWith("/api/compte/")) showLogin();
  if (!resp.ok) throw new Error((body && body.detail) || resp.statusText);
  return body;
}

const offerKey = (o) => `${o.source}/${o.id}`;

/* ---------- Onglets ---------- */

function showTab(name) {
  for (const btn of document.querySelectorAll(".tabs button")) {
    btn.setAttribute("aria-selected", String(btn.dataset.tab === name));
  }
  for (const tab of document.querySelectorAll(".tab")) {
    tab.hidden = tab.id !== `tab-${name}`;
  }
  if (name === "saved") loadSaved();
  if (name === "settings") loadSettings();
}

for (const btn of document.querySelectorAll(".tabs button")) {
  btn.addEventListener("click", () => showTab(btn.dataset.tab));
}

/* ---------- Avertissement de configuration ---------- */

async function refreshWarning() {
  const status = await api("/api/status");
  const { adzuna } = status;
  engine = { ia: status.ia || "aucune", ia_libelle: status.ia_libelle || "sans IA", ia_note: status.ia_note };
  cvKept = !!status.cv_garde;
  $("engine-line").textContent = `Analyse : ${ENGINE_TEXT[engine.ia]}.`;
  const warning = $("config-warning");
  warning.replaceChildren();
  warning.hidden = hosted || (adzuna && engine.ia !== "aucune" && !engine.ia_note);
  if (!warning.hidden) {
    const link = el("a", { href: "#", textContent: "Paramètres" });
    link.addEventListener("click", (e) => {
      e.preventDefault();
      showTab("settings");
    });
    const extras = [
      !adzuna && "une clé Adzuna (gratuite) affiche les offres directement ici",
      engine.ia === "aucune" && "une IA locale (gratuite) ou Claude (payant) améliore les lettres et le CV adapté",
    ].filter(Boolean);
    const parts = [engine.ia_note, "Tout fonctionne gratuitement, sans clé."];
    if (extras.length) parts.push(`Pour aller plus loin : ${extras.join(" ; ")}.`);
    warning.append(parts.filter(Boolean).join(" ") + " Voir ", link, ".");
  }
  return status;
}

/* ---------- Profil et critères ---------- */

function fillCriteria(c) {
  const f = $("criteria-form");
  f.titles.value = (c.titles || []).join("\n");
  f.region.value = c.region || "";
  f.radius_km.value = c.radius_km ?? 50;
  f.skills.value = (c.skills || []).join("\n");
  f.min_years_experience.value = c.min_years_experience ?? "";
  f.min_salary.value = c.min_salary ?? "";
  for (const input of f.querySelectorAll("input[type=checkbox]")) {
    input.checked = (c[input.name] || []).includes(input.value);
  }
  $("criteria-section").hidden = false;
}

function readCriteria() {
  const f = $("criteria-form");
  const checked = (name) => [...f.querySelectorAll(`input[name=${name}]:checked`)].map((i) => i.value);
  return {
    titles: lines(f.titles.value),
    region: f.region.value || null,
    radius_km: num(f.radius_km.value) ?? 50,
    skills: lines(f.skills.value),
    min_years_experience: num(f.min_years_experience.value),
    min_salary: num(f.min_salary.value),
    schedules: checked("schedules"),
    work_modes: checked("work_modes"),
  };
}

function showProfile(profile) {
  const p = $("profile-summary");
  p.hidden = !profile;
  if (profile) {
    const parts = [profile.target_titles[0], profile.region, `${profile.years_experience} ans d'expérience`];
    p.textContent = `Profil mémorisé : ${parts.filter(Boolean).join(" · ")}. Déposez un nouveau CV pour le remplacer.`;
  }
}

async function loadProfile() {
  const { profile, criteria } = await api("/api/profile");
  showProfile(profile);
  if (criteria) fillCriteria(criteria);
}

$("cv-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("cv-status").textContent = "Analyse du CV en cours…";
  try {
    const { profile, criteria, methode, avertissement, cv_garde } = await api("/api/cv", { method: "POST", body: new FormData(e.target) });
    fillCriteria(criteria);
    showProfile(profile);
    cvKept = cv_garde;
    const how = methode === "claude" ? "par Claude" : "sur votre ordinateur";
    $("cv-status").textContent = [avertissement, `Profil extrait ${how} et mémorisé. Vérifiez et ajustez vos critères.`].filter(Boolean).join(" ");
  } catch (err) {
    $("cv-status").textContent = `Erreur : ${err.message}`;
  }
});

$("start-without-cv").addEventListener("click", (e) => {
  e.preventDefault();
  $("criteria-section").hidden = false;
  $("criteria-form").titles.focus();
});

const safeUrl = (u) => (/^https?:\/\//i.test(u) ? u : "#");

/* ---------- Recherche ---------- */

function renderLinks(links) {
  const list = $("links");
  list.replaceChildren();
  for (const l of links) {
    list.append(el("li", {}, el("a", { href: safeUrl(l.url), target: "_blank", rel: "noopener noreferrer", textContent: `${l.title} sur ${l.site}` })));
  }
}

function renderResults({ offres: matches, liens, adzuna }) {
  const list = $("results");
  list.replaceChildren();
  const note = $("results-note");
  note.hidden = adzuna;
  note.textContent = "Ajoutez une clé Adzuna gratuite (onglet Paramètres) pour voir ici les offres classées selon votre profil.";
  if (adzuna && !matches.length) {
    list.append(el("p", { textContent: "Aucune offre ne correspond. Essayez d'élargir vos critères." }));
  }
  renderLinks(liens);
  for (const m of matches) {
    const keep = el("button", { type: "button", className: "secondary small" });
    const setKept = (kept) => {
      keep.textContent = kept ? "Gardée ✓" : "Garder";
      keep.disabled = kept;
    };
    setKept(savedKeys.has(offerKey(m.offer)));
    keep.addEventListener("click", async () => {
      await api("/api/favorites", { method: "POST", json: { offer: m.offer, score: m.score } });
      savedKeys.add(offerKey(m.offer));
      setKept(true);
      updateSavedCount();
    });
    list.append(
      el(
        "li",
        {},
        el("span", { className: "score", textContent: `${m.score} %` }),
        el("a", { href: safeUrl(m.offer.url), target: "_blank", rel: "noopener noreferrer", textContent: m.offer.title }),
        el("p", { textContent: [m.offer.company, m.offer.location].filter(Boolean).join(" · ") }),
        el("p", { className: "hint", textContent: m.reasons.join(" · ") }),
        m.missing_skills.length
          ? el("p", { className: "hint", textContent: `Compétences non mentionnées : ${m.missing_skills.join(", ")}` })
          : null,
        keep,
      ),
    );
  }
  $("results-section").hidden = false;
}

$("criteria-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("search-status").textContent = "Recherche en cours…";
  try {
    const result = await api("/api/search", { method: "POST", json: readCriteria() });
    $("search-status").textContent = "";
    renderResults(result);
  } catch (err) {
    $("search-status").textContent = `Erreur : ${err.message}`;
  }
});

/* ---------- Mes offres ---------- */

function updateSavedCount() {
  $("saved-count").textContent = savedKeys.size ? `(${savedKeys.size})` : "";
}

async function loadSaved() {
  const favorites = await api("/api/favorites");
  savedKeys = new Set(favorites.map((f) => offerKey(f.offer)));
  updateSavedCount();
  const list = $("saved");
  list.replaceChildren();
  if (!favorites.length) {
    list.append(el("p", { className: "hint", textContent: "Aucune offre gardée pour l'instant. Utilisez « Garder » dans les résultats." }));
  }
  for (const f of favorites) {
    const path = `/api/favorites/${encodeURIComponent(f.offer.source)}/${encodeURIComponent(f.offer.id)}`;
    const select = el("select", { ariaLabel: "Statut" });
    for (const [value, label] of Object.entries(STATUSES)) {
      select.append(el("option", { value, textContent: label, selected: value === f.status }));
    }
    select.addEventListener("change", () => api(path, { method: "PATCH", json: { status: select.value } }));
    const note = el("textarea", { rows: 2, value: f.note, placeholder: "Notes (contact, date d'entrevue…)" });
    note.addEventListener("change", () => api(path, { method: "PATCH", json: { note: note.value } }));
    const remove = el("button", { type: "button", className: "secondary small", textContent: "Retirer" });
    remove.addEventListener("click", async () => {
      await api(path, { method: "DELETE" });
      loadSaved();
    });
    const letter = el("textarea", { rows: 12, value: f.letter || "", className: "letter", hidden: !f.letter, ariaLabel: "Lettre de présentation" });
    letter.addEventListener("change", () => api(path, { method: "PATCH", json: { letter: letter.value } }));
    const copy = el("button", { type: "button", className: "secondary small", textContent: "Copier la lettre", hidden: !f.letter });
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(letter.value);
        copy.textContent = "Copiée ✓";
      } catch {
        letter.select();
      }
    });
    const write = el("button", {
      type: "button", className: "secondary small",
      textContent: f.letter ? "Rédiger une nouvelle lettre" : "Rédiger une lettre de présentation",
    });
    write.addEventListener("click", async () => {
      if (letter.value && !confirm("Remplacer la lettre actuelle ?")) return;
      write.disabled = true;
      write.textContent = "Rédaction en cours…";
      try {
        const updated = await api(`${path}/lettre`, { method: "POST" });
        letter.value = updated.letter;
        letter.hidden = false;
        copy.hidden = false;
        write.textContent = "Rédiger une nouvelle lettre";
        $("saved-status").textContent = [
          updated.avertissement,
          updated.methode === "aucune" ? "Lettre préparée à partir d'un modèle : complétez les passages entre crochets." : "Lettre rédigée : relisez-la avant de l'envoyer.",
        ].filter(Boolean).join(" ");
      } catch (err) {
        write.textContent = "Rédiger une lettre de présentation";
        $("saved-status").textContent = `Erreur : ${err.message}`;
      }
      write.disabled = false;
    });
    const adaptPanel = el("div", { className: "adapt", hidden: true });
    const adaptButton = el("button", { type: "button", className: "secondary small", textContent: f.adaptation ? "Voir mon CV adapté" : "Adapter mon CV à cette offre" });
    adaptButton.addEventListener("click", () => {
      adaptPanel.hidden = !adaptPanel.hidden;
      if (!adaptPanel.hidden) renderAdaptation(adaptPanel, path, f);
    });
    list.append(
      el(
        "li",
        { className: "saved-item" },
        f.score !== null ? el("span", { className: "score", textContent: `${f.score} %` }) : null,
        el("a", { href: safeUrl(f.offer.url), target: "_blank", rel: "noopener noreferrer", textContent: f.offer.title }),
        el("p", { textContent: [f.offer.company, f.offer.location].filter(Boolean).join(" · ") }),
        el("div", { className: "row" }, select, write, copy, adaptButton, remove),
        note,
        letter,
        adaptPanel,
      ),
    );
  }
}

/* ---------- CV adapté à une offre ---------- */

const listOf = (items, className) => el("ul", { className }, ...items.map((t) => el("li", { textContent: t })));

function showAdaptationResult(box, path, a, onDone) {
  const out = el("div", {});
  const how = a.methode === "aucune"
    ? "Version gratuite sans IA : un résumé ciblé, fait seulement d'éléments de votre CV, est ajouté en tête. Le reste est inchangé."
    : `Version rédigée par ${a.methode === "claude" ? "Claude" : "l'IA locale"}, vérifiée ensuite par l'application.`;
  out.append(el("p", { className: "hint", textContent: [a.avertissement, how].filter(Boolean).join(" ") }));
  if (a.a_verifier.length) {
    out.append(el("h4", { textContent: "À vérifier avant d'utiliser ce CV" }));
    out.append(el("p", { className: "hint", textContent: "Ces éléments ne figurent pas dans votre CV d'origine. Retirez-les s'ils ne sont pas exacts." }));
    out.append(listOf(a.a_verifier, "warning-list"));
  }
  out.append(el("h4", { textContent: `Ce que l'offre demande et que votre CV montre déjà (${a.exigences_couvertes.length})` }));
  out.append(listOf(a.exigences_couvertes.map((c) => (c.preuve ? `${c.exigence} — « ${c.preuve} »` : c.exigence)), "ok-list"));
  out.append(el("h4", { textContent: `Demandé par l'offre mais absent de votre CV (${a.exigences_absentes.length})` }));
  out.append(el("p", { className: "hint", textContent: "Rien n'a été ajouté pour ces points. Si vous les avez réellement, ajoutez-les vous-même avec un exemple ; sinon, préparez une réponse pour l'entrevue." }));
  out.append(listOf(a.exigences_absentes, "missing-list"));
  out.append(el("h4", { textContent: "Conseils" }));
  out.append(listOf(a.conseils, ""));
  if (a.changements.length) {
    out.append(el("h4", { textContent: "Changements apportés" }));
    out.append(listOf(a.changements.map((c) => `${c.section} : ${c.raison}`), ""));
  }
  out.append(el("h4", { textContent: "CV adapté" }));
  const cv = el("textarea", { rows: 16, value: a.cv_adapte, className: "cv", readOnly: true, ariaLabel: "CV adapté" });
  const copy = el("button", { type: "button", className: "secondary small", textContent: "Copier le CV adapté" });
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(cv.value);
      copy.textContent = "Copié ✓";
    } catch {
      cv.select();
    }
  });
  const word = el("a", { className: "button secondary small", href: `${path}/cv.docx`, textContent: "Télécharger en Word", download: "" });
  const diffBox = el("div", { className: "diff", hidden: true });
  for (const d of a.differences) {
    if (d.type === "egal") continue;
    diffBox.append(el("div", { className: d.type, textContent: (d.type === "ajout" ? "+ " : "− ") + d.texte }));
  }
  if (!diffBox.childElementCount) diffBox.append(el("div", { textContent: "Aucune différence." }));
  const diffButton = el("button", { type: "button", className: "secondary small", textContent: "Voir ce qui a changé" });
  diffButton.addEventListener("click", () => {
    diffBox.hidden = !diffBox.hidden;
    diffButton.textContent = diffBox.hidden ? "Voir ce qui a changé" : "Masquer les changements";
  });
  const redo = el("button", { type: "button", className: "secondary small", textContent: "Refaire l'adaptation" });
  redo.addEventListener("click", onDone);
  out.append(cv, el("div", { className: "row" }, copy, word, diffButton, redo), diffBox);
  box.replaceChildren(out);
}

function renderAdaptation(box, path, fav) {
  if (fav.adaptation) {
    showAdaptationResult(box, path, fav.adaptation, () => askForCv(box, path, fav));
  } else {
    askForCv(box, path, fav);
  }
}

function askForCv(box, path, fav) {
  const form = el("form", {});
  const file = el("input", { type: "file", name: "file", accept: ".pdf,.docx,.txt,.md" });
  const keep = el("label", { className: "consent", hidden: hosted || cvKept },
    el("input", { type: "checkbox", name: "garder", value: "true" }),
    " Garder ce CV sur cet ordinateur pour les prochaines offres");
  const status = el("p", { className: "status", role: "status" });
  const go = el("button", { type: "submit", textContent: "Comparer et adapter mon CV" });
  form.append(
    el("p", { className: "hint", textContent: `L'application compare votre CV à l'offre, puis propose une version adaptée sans rien inventer. Moteur : ${ENGINE_TEXT[engine.ia]}.` }),
    el("label", {}, cvKept ? "Votre CV gardé sera utilisé. Pour en utiliser un autre, choisissez un fichier : " : "Votre CV (PDF texte, Word ou texte) : ", file),
    keep, go, status,
  );
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!cvKept && !file.files.length) {
      status.textContent = "Choisissez d'abord le fichier de votre CV.";
      return;
    }
    go.disabled = true;
    status.textContent = engine.ia === "aucune" ? "Comparaison en cours…" : "Adaptation en cours (cela peut prendre une minute ou plus)…";
    try {
      const updated = await api(`${path}/cv`, { method: "POST", body: new FormData(form) });
      if (form.garder.checked) cvKept = true;
      fav.adaptation = updated.adaptation;
      showAdaptationResult(box, path, updated.adaptation, () => askForCv(box, path, fav));
    } catch (err) {
      status.textContent = `Erreur : ${err.message}`;
      go.disabled = false;
    }
  });
  box.replaceChildren(form);
}

$("show-manual").addEventListener("click", () => {
  $("manual-form").hidden = !$("manual-form").hidden;
});

function fillOffer(o) {
  const f = $("manual-form");
  for (const name of ["title", "company", "location", "salary_min", "salary_max", "schedule", "work_mode"]) {
    if (o[name] !== null && o[name] !== undefined && o[name] !== "") f[name].value = o[name];
  }
  if (o.description && !f.description.value.trim()) f.description.value = o.description;
  if (o.url) f.url.value = o.url;
}

async function readOffer(json, button) {
  const status = $("manual-status");
  button.disabled = true;
  status.textContent = engine.ia === "locale" ? "Lecture en cours (l'IA locale peut prendre une minute)…" : "Lecture en cours…";
  try {
    const o = await api("/api/offre/analyser", { method: "POST", json });
    fillOffer(o);
    const found = ["title", "company", "location", "salary_min", "schedule", "work_mode"].filter((k) => o[k]).length;
    status.textContent = [o.avertissement, `Fiche remplie (${found} champ(s) trouvé(s)). Vérifiez avant d'ajouter.`].filter(Boolean).join(" ");
  } catch (err) {
    status.textContent = err.message;
  }
  button.disabled = false;
}

$("read-url").addEventListener("click", (e) => {
  const url = $("manual-form").url.value.trim();
  if (!url) {
    $("manual-status").textContent = "Collez d'abord l'adresse de l'offre.";
    return;
  }
  readOffer({ url }, e.target);
});

$("read-text").addEventListener("click", (e) => {
  const texte = $("manual-form").description.value.trim();
  if (!texte) {
    $("manual-status").textContent = "Collez d'abord le texte de l'annonce dans Description.";
    return;
  }
  readOffer({ texte }, e.target);
});

$("manual-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/favorites/manuel", {
      method: "POST",
      json: {
        title: f.title.value, company: f.company.value || null, location: f.location.value || null,
        url: f.url.value, description: f.description.value,
        salary_min: num(f.salary_min.value), salary_max: num(f.salary_max.value),
        schedule: f.schedule.value || null, work_mode: f.work_mode.value || null,
      },
    });
    $("manual-status").textContent = "";
    f.reset();
    f.hidden = true;
    $("saved-status").textContent = "Offre ajoutée.";
    loadSaved();
  } catch (err) {
    $("saved-status").textContent = `Erreur : ${err.message}`;
  }
});

/* ---------- Paramètres ---------- */

function showCvKept() {
  $("cv-kept-line").textContent = cvKept
    ? "Le texte de votre CV est gardé sur cet ordinateur pour l'adapter aux offres."
    : "Le texte de votre CV n'est pas gardé.";
  $("forget-cv").hidden = !cvKept;
}

async function loadEngine() {
  const info = await api("/api/ia");
  const f = $("engine-form");
  for (const radio of f.querySelectorAll("input[name=moteur]")) radio.checked = radio.value === info.moteur;
  f.consentement.checked = info.consentement_claude;
  const select = f.modele;
  select.replaceChildren(...info.ollama_modeles.map((m) => el("option", { value: m, textContent: m, selected: m === info.modele })));
  const actuel = info.actuel;
  $("engine-status").textContent = [
    `Moteur utilisé maintenant : ${ENGINE_TEXT[actuel.ia]}.`,
    actuel.ia_note,
    info.moteur === "locale" && !info.ollama_modeles.length ? "Ollama n'est pas lancé ou n'a aucun modèle : la version sans IA est utilisée en attendant." : "",
  ].filter(Boolean).join(" ");
  syncEngineForm();
}

function syncEngineForm() {
  const f = $("engine-form");
  const choice = f.querySelector("input[name=moteur]:checked")?.value;
  $("claude-consent").hidden = choice !== "claude";
  $("model-label").hidden = choice !== "locale" || !f.modele.options.length;
}

$("engine-form").addEventListener("change", syncEngineForm);

$("engine-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const moteur = f.querySelector("input[name=moteur]:checked")?.value || "aucune";
  try {
    await api("/api/ia", { method: "PUT", json: { moteur, modele: f.modele.value || null, consentement: f.consentement.checked } });
    $("engine-form-status").textContent = "Choix enregistré.";
    await loadEngine();
    await refreshWarning();
  } catch (err) {
    $("engine-form-status").textContent = `Erreur : ${err.message}`;
  }
});

async function loadSettings() {
  showCvKept();
  if (hosted) return;
  loadEngine();
  const status = await api("/api/settings");
  for (const badge of document.querySelectorAll(".badge")) {
    const ok = status[badge.dataset.key];
    badge.textContent = ok ? "enregistrée" : "manquante";
    badge.className = `badge ${ok ? "ok" : "missing"}`;
  }
}

$("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const update = {};
  for (const input of e.target.querySelectorAll("input")) {
    if (input.value.trim()) update[input.name] = input.value.trim();
  }
  try {
    await api("/api/settings", { method: "PUT", json: update });
    e.target.reset();
    $("settings-status").textContent = "Clés enregistrées.";
    await loadSettings();
    await refreshWarning();
  } catch (err) {
    $("settings-status").textContent = `Erreur : ${err.message}`;
  }
});

$("forget-cv").addEventListener("click", async () => {
  await api("/api/cv-base", { method: "DELETE" });
  cvKept = false;
  showCvKept();
  $("settings-status").textContent = "CV gardé effacé.";
});

/* ---------- Journal et « Transmettre Log » ---------- */

$("send-log").addEventListener("click", async () => {
  const button = $("send-log");
  button.disabled = true;
  $("log-panel").hidden = false;
  $("log-status").textContent = "Préparation du courriel…";
  try {
    const r = await api("/api/journal/transmettre", { method: "POST" });
    $("log-preview").textContent = r.message;
    $("log-preview").dataset.full = r.contenu;
    $("log-status").textContent = r.courriel_ouvert
      ? `Votre messagerie s'ouvre avec un courriel prêt${r.destinataire ? "" : " (ajoutez l'adresse du destinataire)"}. Joignez-y le fichier ${r.fichier}, enregistré dans ${r.dossier}, puis envoyez.`
      : `Aucune messagerie n'a pu s'ouvrir. Le journal est enregistré dans ${r.dossier} (${r.fichier}). Vous pouvez aussi le copier ci-dessous et le coller dans votre messagerie web (Gmail, Outlook.com…)${r.destinataire ? `, à envoyer à ${r.destinataire}` : ""}.`;
  } catch (err) {
    $("log-status").textContent = `Erreur : ${err.message}`;
  }
  button.disabled = false;
});

$("copy-log").addEventListener("click", async () => {
  const text = $("log-preview").dataset.full || $("log-preview").textContent;
  try {
    await navigator.clipboard.writeText(text);
    $("copy-log").textContent = "Copié ✓";
  } catch {
    $("log-status").textContent = "La copie a échoué : utilisez « Télécharger le journal ».";
  }
});

$("clear-log").addEventListener("click", async () => {
  if (!confirm("Effacer le journal technique ?")) return;
  await api("/api/journal", { method: "DELETE" });
  $("log-panel").hidden = true;
});

$("forget-profile").addEventListener("click", async () => {
  await api("/api/profile", { method: "DELETE" });
  cvKept = false;
  showCvKept();
  showProfile(null);
  $("criteria-form").reset();
  $("criteria-section").hidden = true;
  $("settings-status").textContent = "Profil effacé.";
});

$("restore-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const body = new FormData();
  body.append("file", file);
  try {
    const { offres } = await api("/api/sauvegarde", { method: "POST", body });
    $("backup-status").textContent = `Sauvegarde restaurée : profil, critères et ${offres} offre(s).`;
    await Promise.all([loadProfile(), loadSaved()]);
  } catch (err) {
    $("backup-status").textContent = `Erreur : ${err.message}`;
  }
  e.target.value = "";
});

/* ---------- Compte (version en ligne) ---------- */

function showLogin() {
  $("app-area").hidden = true;
  $("login-area").hidden = false;
}

function toggleSignup(signup) {
  $("signup-section").hidden = !signup;
  $("login-section").hidden = signup;
}

$("show-signup").addEventListener("click", (e) => {
  e.preventDefault();
  toggleSignup(true);
});
$("show-login").addEventListener("click", (e) => {
  e.preventDefault();
  toggleSignup(false);
});

async function submitAccount(e, path, statusId) {
  e.preventDefault();
  const f = e.target;
  const body = { email: f.email.value, password: f.password.value };
  if (f.consent) {
    body.consent = f.consent.checked;
    body.invitation = f.invitation.value;
  }
  try {
    await api(path, { method: "POST", json: body });
    f.reset();
    $(statusId).textContent = "";
    await start();
  } catch (err) {
    $(statusId).textContent = err.message;
  }
}

$("login-form").addEventListener("submit", (e) => submitAccount(e, "/api/compte/connexion", "login-status"));
$("signup-form").addEventListener("submit", (e) => submitAccount(e, "/api/compte/inscription", "signup-status"));

$("logout").addEventListener("click", async () => {
  await api("/api/compte/deconnexion", { method: "POST" });
  location.reload();
});

$("delete-account").addEventListener("click", async () => {
  if (!confirm("Supprimer définitivement votre compte et toutes vos données ?")) return;
  await api("/api/compte", { method: "DELETE" });
  location.reload();
});

/* ---------- Démarrage ---------- */

async function start() {
  const status = await api("/api/status");
  hosted = status.en_ligne;
  if (hosted) {
    $("settings-tab-label").textContent = "Mon compte";
    $("keys-area").hidden = true;
    $("account-area").hidden = false;
    $("delete-area").hidden = false;
    $("journal-area").hidden = true;
    $("keep-cv-label").hidden = true;
    $("saved-hint").textContent = "Les offres gardées et l'avancement de vos candidatures, liés à votre compte.";
    $("invitation-label").hidden = !status.code_invitation;
    $("signup-form").invitation.required = status.code_invitation;
    if (!status.connecte) {
      showLogin();
      return;
    }
    $("account-email").textContent = status.courriel;
  }
  $("login-area").hidden = true;
  $("app-area").hidden = false;
  await refreshWarning();
  await Promise.all([loadProfile(), loadSaved()]);

}

start();
