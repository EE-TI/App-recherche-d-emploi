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
  const { claude, adzuna } = await api("/api/status");
  const missing = [!claude && "la clé Claude", !adzuna && "les clés Adzuna"].filter(Boolean);
  const warning = $("config-warning");
  warning.replaceChildren();
  warning.hidden = !missing.length;
  if (missing.length && hosted) {
    warning.append("Le service n'est pas encore configuré. Prévenez son administrateur.");
  } else if (missing.length) {
    const link = el("a", { href: "#", textContent: "onglet Paramètres" });
    link.addEventListener("click", (e) => {
      e.preventDefault();
      showTab("settings");
    });
    warning.append(`Il manque ${missing.join(" et ")}. Ajoutez-les dans l'`, link, ".");
  }
  return { claude, adzuna };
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
    const { profile, criteria } = await api("/api/cv", { method: "POST", body: new FormData(e.target) });
    fillCriteria(criteria);
    showProfile(profile);
    $("cv-status").textContent = "Profil extrait et mémorisé. Vérifiez et ajustez vos critères.";
  } catch (err) {
    $("cv-status").textContent = `Erreur : ${err.message}`;
  }
});

/* ---------- Recherche ---------- */

function renderResults(matches) {
  const list = $("results");
  list.replaceChildren();
  if (!matches.length) {
    list.append(el("p", { textContent: "Aucune offre ne correspond. Essayez d'élargir vos critères." }));
  }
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
        el("a", { href: m.offer.url, target: "_blank", rel: "noopener", textContent: m.offer.title }),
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
    const matches = await api("/api/search", { method: "POST", json: readCriteria() });
    $("search-status").textContent = "";
    renderResults(matches);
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
    list.append(
      el(
        "li",
        { className: "saved-item" },
        f.score !== null ? el("span", { className: "score", textContent: `${f.score} %` }) : null,
        el("a", { href: f.offer.url, target: "_blank", rel: "noopener", textContent: f.offer.title }),
        el("p", { textContent: [f.offer.company, f.offer.location].filter(Boolean).join(" · ") }),
        el("div", { className: "row" }, select, remove),
        note,
      ),
    );
  }
}

/* ---------- Paramètres ---------- */

async function loadSettings() {
  if (hosted) return;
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

$("forget-profile").addEventListener("click", async () => {
  await api("/api/profile", { method: "DELETE" });
  showProfile(null);
  $("criteria-form").reset();
  $("criteria-section").hidden = true;
  $("settings-status").textContent = "Profil effacé.";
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
  const [{ claude, adzuna }] = await Promise.all([refreshWarning(), loadProfile(), loadSaved()]);
  if (!hosted && !claude && !adzuna) showTab("settings");
}

start();
