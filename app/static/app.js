const $ = (id) => document.getElementById(id);
const lines = (v) => v.split("\n").map((s) => s.trim()).filter(Boolean);
const num = (v) => (v === "" ? null : Number(v));

async function errorText(resp) {
  try {
    return (await resp.json()).detail || resp.statusText;
  } catch {
    return resp.statusText;
  }
}

function fillCriteria(c) {
  const f = $("criteria-form");
  f.titles.value = (c.titles || []).join("\n");
  f.region.value = c.region || "";
  f.radius_km.value = c.radius_km ?? 50;
  f.skills.value = (c.skills || []).join("\n");
  f.min_years_experience.value = c.min_years_experience ?? "";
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

function renderResults(matches) {
  const list = $("results");
  list.replaceChildren();
  if (!matches.length) {
    list.textContent = "Aucune offre ne correspond. Essayez d'élargir vos critères.";
  }
  for (const m of matches) {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.href = m.offer.url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = m.offer.title;
    const score = document.createElement("span");
    score.className = "score";
    score.textContent = `${m.score} %`;
    const meta = document.createElement("p");
    meta.textContent = [m.offer.company, m.offer.location].filter(Boolean).join(" · ");
    const why = document.createElement("p");
    why.className = "hint";
    why.textContent = m.reasons.join(" · ");
    li.append(score, a, meta, why);
    if (m.missing_skills.length) {
      const miss = document.createElement("p");
      miss.className = "hint";
      miss.textContent = `Compétences non mentionnées : ${m.missing_skills.join(", ")}`;
      li.append(miss);
    }
    list.append(li);
  }
  $("results-section").hidden = false;
}

$("cv-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("cv-status").textContent = "Analyse du CV en cours…";
  const resp = await fetch("/api/cv", { method: "POST", body: new FormData(e.target) });
  if (!resp.ok) {
    $("cv-status").textContent = `Erreur : ${await errorText(resp)}`;
    return;
  }
  const { criteria } = await resp.json();
  fillCriteria(criteria);
  $("cv-status").textContent = "Profil extrait. Vérifiez et ajustez vos critères.";
  $("criteria-section").hidden = false;
});

$("criteria-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("search-status").textContent = "Recherche en cours…";
  const resp = await fetch("/api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(readCriteria()),
  });
  if (!resp.ok) {
    $("search-status").textContent = `Erreur : ${await errorText(resp)}`;
    return;
  }
  $("search-status").textContent = "";
  renderResults(await resp.json());
});

(async () => {
  const resp = await fetch("/api/status");
  if (!resp.ok) return;
  const { claude, adzuna } = await resp.json();
  const missing = [!claude && "Claude (ANTHROPIC_API_KEY)", !adzuna && "Adzuna (ADZUNA_APP_ID et ADZUNA_APP_KEY)"].filter(Boolean);
  if (missing.length) {
    $("config-warning").textContent = `Clés manquantes dans le fichier .env : ${missing.join(", ")}.`;
    $("config-warning").hidden = false;
  }
})();
