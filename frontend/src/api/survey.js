import { authFetch, getCsrfToken } from "../features/auth/api.js";
import { href } from "../base.js";

async function request(method, answers) {
  const options = { method, credentials: "include" };
  if (method !== "GET") {
    options.headers = {
      "Content-Type": "application/json",
      "X-CSRFToken": await getCsrfToken(),
    };
    options.body = JSON.stringify(answers);
  }
  const response = await authFetch(href("/api/survey/"), options);
  const data = response.headers.get("content-type")?.includes("application/json")
    ? await response.json() : {};
  if (!response.ok) {
    const error = new Error(data.detail || Object.entries(data).map(([field, errors]) =>
      `${field.replaceAll("_", " ")}: ${Array.isArray(errors) ? errors.join(" ") : JSON.stringify(errors)}`
    ).join("\n") || "Could not load or save your survey. Please try again.");
    error.status = response.status;
    throw error;
  }
  return data.survey;
}

export const getSurvey = () => request("GET");
export const saveSurvey = answers => request("PUT", answers);
