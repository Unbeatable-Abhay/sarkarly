import { apiGet, apiPost } from "./client";

const pendingDetails = new Map();

function getHomeSchemes() {
  return apiGet("/home_schemes");
}

function getHomeSchemeDetails(schemeName) {
  return apiPost("/home_scheme_details", { query: schemeName });
}

function matchSchemes(query, excludeNames = []) {
  return apiPost("/scheme_match", { query, exclude: excludeNames });
}

function getSchemeDetails(schemeName, accessToken) {
  const existingRequest = pendingDetails.get(schemeName);

  if (existingRequest) {
    return existingRequest;
  }

  const request = apiPost("/scheme_details", { query: schemeName }, accessToken);
  pendingDetails.set(schemeName, request);

  const removeRequest = () => {
    pendingDetails.delete(schemeName);
  };
  request.then(removeRequest, removeRequest);

  return request;
}

function searchDirectory(query, excludeNames = []) {
  return apiPost("/scheme_directory", { query, exclude: excludeNames });
}

function refreshScheme(schemeName, accessToken) {
  return apiPost("/scheme_refresh", { query: schemeName }, accessToken);
}

export { getHomeSchemes, getHomeSchemeDetails, matchSchemes, getSchemeDetails, searchDirectory, refreshScheme };