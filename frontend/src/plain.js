import { getCurrentUser, signIn, signUp, signOut } from "./features/auth/api.js";
import { getSurvey, saveSurvey } from "./api/survey.js";
import { createDining } from "./dining.js";
import { createPlates } from "./plates.js";
import { href, route } from "./base.js";

// Keep the root-absolute links in index.html inside the deployment subpath.
for (const link of document.querySelectorAll('a[href^="/"]')) {
  link.setAttribute("href", href(link.getAttribute("href")));
}

const pages = [...document.querySelectorAll("[data-page]")];
const dialog = document.querySelector("#login-dialog");
let user = null;
let sessionReady = false;
let sessionPromise;
let surveyLoadedFor = null;
let surveyLoadingFor = null;
let surveyVersion = 0;
const surveyForm = document.querySelector("#survey-form");
const surveyFields = document.querySelector("#survey-fields");
const surveyStatus = document.querySelector("#survey-status");
const surveyRetry = document.querySelector("#survey-retry");
const surveyDialog = document.querySelector("#survey-dialog");
const remindedUsers = new Set();

function updateSurveyReminder() {
  const path = route();
  if (!user) {
    surveyDialog.close();
    return;
  }
  if (!sessionReady || ["/sign-in", "/sign-up"].includes(path)) return;
  if (document.querySelector("dialog[open]")) return;
  const requested = new URLSearchParams(location.search).get("survey") === "1";
  if (requested) {
    history.replaceState({}, "", location.pathname);
    openSurvey();
    return;
  }
  if (user.has_completed_survey !== false) return;
  const key = `forkcast-survey-form-prompt:${user.id}`;
  if (remindedUsers.has(user.id)) return;
  try {
    if (sessionStorage.getItem(key)) return;
  } catch { /* The in-memory set handles browsers with storage disabled. */ }
  remindedUsers.add(user.id);
  try { sessionStorage.setItem(key, "shown"); } catch { /* Optional session persistence. */ }
  openSurvey();
}

async function openSurvey() {
  if (!sessionReady) await sessionPromise;
  if (!user) {
    requireLogin("/?survey=1");
    return;
  }
  const key = `forkcast-survey-form-prompt:${user.id}`;
  remindedUsers.add(user.id);
  try { sessionStorage.setItem(key, "shown"); } catch { /* Optional session persistence. */ }
  if (!surveyDialog.open) {
    surveyDialog.showModal();
    document.querySelector("#survey-dialog-title").focus({preventScroll: true});
  }
  updateSurvey();
}

for (const button of document.querySelectorAll("[data-open-survey]")) {
  button.addEventListener("click", openSurvey);
}
document.querySelector("#close-survey").addEventListener("click", () => surveyDialog.close());
// Wait until another dialog closes rather than stacking reminders over it.
document.addEventListener("close", updateSurveyReminder, true);

function resetSurvey() {
  surveyVersion++;
  surveyLoadedFor = null;
  surveyLoadingFor = null;
  surveyForm.reset();
  surveyForm.querySelectorAll("[data-extra-option]").forEach(option => option.remove());
  surveyFields.disabled = true;
  surveyRetry.hidden = true;
}

function fillSurveyOptions(name, values) {
  const options = [...surveyForm.querySelectorAll(`input[name="${name}"]`)];
  for (const value of values) {
    if (options.some(option => option.value === value)) continue;
    const label = document.createElement("label");
    label.className = "choice";
    label.dataset.extraOption = "true";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = name;
    input.value = value;
    label.append(input, document.createTextNode(` ${value}`));
    options[0].closest("fieldset").append(label);
  }
  surveyForm.querySelectorAll(`input[name="${name}"]`).forEach(option => {
    option.checked = values.includes(option.value);
  });
}

async function loadSurvey() {
  const studentId = user.id;
  const version = ++surveyVersion;
  surveyLoadingFor = studentId;
  surveyFields.disabled = true;
  surveyRetry.hidden = true;
  surveyStatus.textContent = "Loading your survey…";
  try {
    const saved = await getSurvey();
    if (version !== surveyVersion || user?.id !== studentId) return;
    surveyForm.reset();
    surveyForm.querySelectorAll("[data-extra-option]").forEach(option => option.remove());
    if (saved) {
      fillSurveyOptions("diet", saved.dietary_restrictions);
      fillSurveyOptions("cuisine", saved.favorite_cuisines);
      fillSurveyOptions("allergy", saved.allergies || []);
      fillSurveyOptions("priority", saved.meal_priorities || []);
      surveyForm.elements.disliked_ingredients.value = (saved.disliked_ingredients || []).join(", ");
      surveyForm.elements.spice_preference.value = saved.spice_preference || "any";
      surveyForm.elements.other_preferences.value = saved.other_preferences;
    }
    surveyLoadedFor = studentId;
    user.has_completed_survey = Boolean(saved);
    surveyStatus.textContent = saved
      ? `Your saved preferences are below. Last saved: ${saved.date_taken}. You can update them anytime.`
      : "Tell us what you enjoy. All questions are optional. Save your answers when you’re ready.";
    surveyFields.disabled = false;
    updateAccount();
  } catch (error) {
    if (version !== surveyVersion || user?.id !== studentId) return;
    surveyStatus.textContent = error.status === 403 || error.status === 401
      ? "Your session has expired. Sign in again to load your survey."
      : error.message;
    document.querySelector("#survey-login").hidden = ![401, 403].includes(error.status);
    surveyRetry.hidden = false;
  } finally {
    if (version === surveyVersion) surveyLoadingFor = null;
  }
}

function updateSurvey() {
  if (!surveyDialog.open) return;
  document.querySelector("#survey-login").hidden = !sessionReady || Boolean(user);
  if (!sessionReady || !user) {
    surveyFields.disabled = true;
    surveyRetry.hidden = true;
    surveyStatus.textContent = sessionReady
      ? "Sign in to save your dining preferences."
      : "Checking your account…";
    return;
  }
  if (surveyLoadedFor !== user.id && surveyLoadingFor !== user.id) loadSurvey();
}

surveyRetry.addEventListener("click", () => { if (user) loadSurvey(); });
surveyForm.addEventListener("reset", () => {
  surveyForm.querySelectorAll('input[name="priority"]').forEach(input => input.setCustomValidity(""));
});
surveyForm.addEventListener("change", event => {
  if (event.target.name !== "priority") return;
  const priorities = [...surveyForm.querySelectorAll('input[name="priority"]')];
  const tooMany = priorities.filter(input => input.checked).length > 3;
  priorities[0].setCustomValidity(tooMany ? "Choose up to three meal priorities." : "");
});
surveyForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!user || surveyLoadedFor !== user.id || surveyFields.disabled) return;
  const studentId = user.id;
  const version = ++surveyVersion;
  const values = new FormData(surveyForm);
  const button = document.querySelector("#survey-submit");
  surveyFields.disabled = true;
  button.textContent = "Saving…";
  surveyStatus.textContent = "Saving your preferences…";
  try {
    const saved = await saveSurvey({
      dietary_restrictions: values.getAll("diet"),
      favorite_cuisines: values.getAll("cuisine"),
      allergies: values.getAll("allergy"),
      disliked_ingredients: [...new Set(values.get("disliked_ingredients").split(/[,\n]/).map(item => item.trim()).filter(Boolean))],
      spice_preference: values.get("spice_preference"),
      meal_priorities: values.getAll("priority"),
      other_preferences: values.get("other_preferences"),
    });
    if (version !== surveyVersion || user?.id !== studentId) return;
    user.has_completed_survey = true;
    surveyDialog.close();
    updateAccount();
    message("Dining preferences saved.");
  } catch (error) {
    if (version !== surveyVersion || user?.id !== studentId) return;
    surveyStatus.textContent = `Your changes were not saved. ${error.message}`;
    if ([401, 403].includes(error.status)) document.querySelector("#survey-login").hidden = false;
  } finally {
    button.textContent = "Save survey";
    if (version === surveyVersion && user?.id === studentId) surveyFields.disabled = false;
  }
});

function message(text = "") {
  const element = document.querySelector("#global-message");
  element.textContent = text;
  element.hidden = !text;
}

function updateAccount() {
  const accountStatus = document.querySelector("#account-status");
  accountStatus.textContent = user ? `Signed in as ${user.email}` : "";
  accountStatus.hidden = !user;
  document.querySelector("#survey-prompt").hidden = !sessionReady || Boolean(user?.has_completed_survey);
  for (const prompt of document.querySelectorAll("[data-survey-prompt]")) {
    prompt.hidden = !sessionReady || Boolean(user?.has_completed_survey);
  }
  document.querySelector("#sign-in-link").hidden = Boolean(user);
  document.querySelector("#sign-up-link").hidden = Boolean(user);
  document.querySelector("#sign-out").hidden = !user;
  document.querySelector("#open-preferences").hidden = !user;
  updateSurvey();
  if (sessionReady) { dining.loadPage(route()); plates.loadPage(route()); }
  updateSurveyReminder();
}

function returnPath() {
  const next = new URLSearchParams(location.search).get("next");
  // Only accept routes belonging to this app, including after a full page reload.
  const allowed = pages.map(page => page.dataset.page).filter(path => !["/sign-in", "/sign-up", "/not-found"].includes(path));
  if (!next) return "/";
  const target = new URL(href(next), location.origin);
  const path = route(target.pathname);
  return target.origin === location.origin && allowed.includes(path) ? path + target.search : "/";
}

function navigate(path) {
  history.pushState({}, "", href(path));
  render();
  document.querySelector("#main").focus();
}

function requireLogin(next) {
  document.querySelector("#dialog-sign-in").href = href(`/sign-in?next=${encodeURIComponent(next)}`);
  document.querySelector("#dialog-sign-up").href = href(`/sign-up?next=${encodeURIComponent(next)}`);
  dialog.showModal();
}

function render() {
  if (route() === "/survey") {
    history.replaceState({}, "", href("/?survey=1"));
  }
  const path = route();
  const active = pages.find(page => page.dataset.page === path) || pages.find(page => page.dataset.page === "/not-found");
  for (const page of pages) page.hidden = page !== active;
  for (const link of document.querySelectorAll("nav a")) {
    if (route(new URL(link.href).pathname) === path) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${active.querySelector("h1").textContent} · Forkcast`;
  const next = new URLSearchParams(location.search).get("next");
  for (const link of document.querySelectorAll("#sign-in-form ~ p a, #sign-up-form ~ p a")) {
    const url = new URL(link.href);
    const linkPath = route(url.pathname);
    if (["/sign-in", "/sign-up"].includes(linkPath)) link.href = href(`${linkPath}${next ? `?next=${encodeURIComponent(returnPath())}` : ""}`);
  }
  updateSurvey();
  if (sessionReady) { dining.loadPage(path); plates.loadPage(path); }
  updateSurveyReminder();
}

document.addEventListener("click", event => {
  const link = event.target.closest("a");
  if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target || link.hasAttribute("download")) return;
  const url = new URL(link.href);
  if (url.origin !== location.origin) return;
  event.preventDefault();
  dialog.close();
  message();
  navigate(route(url.pathname) + url.search);
});
window.addEventListener("popstate", render);
document.querySelector("#close-dialog").addEventListener("click", () => dialog.close());

for (const type of ["sign-in", "sign-up"]) {
  const form = document.querySelector(`#${type}-form`);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const button = form.querySelector("button");
    const error = form.querySelector(".form-message");
    const label = button.textContent;
    const values = new FormData(form);
    error.hidden = true;
    button.disabled = true;
    button.textContent = type === "sign-in" ? "Signing in…" : "Creating account…";
    try {
      await sessionPromise;
      if (type === "sign-up") {
        await signUp(values.get("email"), values.get("username"), values.get("password"));
        const next = returnPath();
        form.reset();
        navigate(`/sign-in?next=${encodeURIComponent(next)}`);
        document.querySelector("#login-email").value = values.get("email");
        message("Account created. Sign in to continue.");
      } else {
        const data = await signIn(values.get("email"), values.get("password"));
        user = data.user;
        resetSurvey();
        dining.reset();
        plates.reset();
        form.reset();
        updateAccount();
        const next = returnPath();
        navigate(next);
        message("You are signed in.");
      }
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
      button.textContent = label;
    }
  });
}

document.querySelector("#sign-out").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await signOut();
    user = null;
    // Clear account-specific drafts before returning to guest browsing.
    resetSurvey();
    dining.reset();
    plates.reset();
    updateAccount();
    navigate("/");
    message("You are signed out.");
  } catch (failure) {
    message(failure.message);
  } finally {
    button.disabled = false;
  }
});

const dining = createDining({getUser: () => user, requireLogin, report: message});
const plates = createPlates({getUser: () => user, requireLogin, report: message});

render();
sessionPromise = getCurrentUser().then(current => {
  user = current;
}).catch(() => {
  message("We couldn’t check your session. Make sure the app server is running, then refresh.");
}).finally(() => {
  sessionReady = true;
  updateAccount();
});
