import axios from "axios";

// During dev, Vite proxies /api -> http://localhost:8000 (see vite.config.js).
const api = axios.create({ baseURL: "/" });

// attach JWT from localStorage on every request
api.interceptors.request.use((cfg) => {
  const token = localStorage.getItem("token");
  if (token) cfg.headers.Authorization = `Bearer ${token}`;
  return cfg;
});

// on 401, clear token so the app bounces to login
api.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err?.response?.status === 401) {
      localStorage.removeItem("token");
    }
    return Promise.reject(err);
  }
);

export const auth = {
  requestOtp: (email) => api.post("/api/auth/request-otp", { email }),
  verifyOtp: (email, code) => api.post("/api/auth/verify-otp", { email, code }),
  me: () => api.get("/api/auth/me"),
};

export const content = {
  plans: () => api.get("/api/plans"),
  bySubcategory: (region, language) => api.get("/api/by-subcategory", {
    params: {
      ...(region && region !== "all" ? { region } : {}),
      ...(language && language !== "all" ? { language } : {}),
    },
  }),
  byCategory: () => api.get("/api/by-category"),
  article: (id) => api.get(`/api/article/${id}`),
  byDate: (day) => api.get("/api/by-date", { params: { day } }),
  companies: () => api.get("/api/companies"),
  regions: () => api.get("/api/regions"),
  languages: () => api.get("/api/languages"),
  markets: () => api.get("/api/markets"),
  stats: () => api.get("/api/stats"),
  meta: () => api.get("/api/meta"),
};

export const analytics = {
  // region: "all" | "Indian" | "International" | "Unknown"
  historic: (region = "all") =>
    api.get("/api/analytics/historic", { params: { region } }),
  fresh: (limit = 30, region = "all") =>
    api.get("/api/analytics/fresh", { params: { limit, region } }),
  company: (name) => api.get("/api/analytics/company", { params: { name } }),
  category: () => api.get("/api/analytics/category"),
};

export const watchlist = {
  catalog: () => api.get("/api/watchlist/catalog"),
  list: () => api.get("/api/watchlist"),
  add: (symbol, label) => api.post("/api/watchlist", { symbol, label }),
  remove: (id) => api.delete(`/api/watchlist/${id}`),
};

export const personalization = {
  getCompanies: () => api.get("/api/me/companies"),
  setCompanies: (companies) => api.put("/api/me/companies", { companies }),
  getDigest: () => api.get("/api/me/digest"),
  setDigest: (prefs) => api.put("/api/me/digest", prefs),
  sendDigestNow: () => api.post("/api/me/digest/send-now"),
};

export const actions = {
  refresh: (body = {}) => api.post("/api/refresh", body),
  analyze: (limit = 5) => api.post("/api/analyze", null, { params: { limit } }),
  analyzeOne: (id) => api.post(`/api/analyze/${id}`),
  resolveUrl: (id) => api.post(`/api/articles/${id}/resolve-url`),
  subscribe: (plan) => api.post("/api/subscribe", { plan }),
};

export const admin = {
  overview: () => api.get("/api/admin/overview"),
  users: (q) => api.get("/api/admin/users", { params: q ? { q } : {} }),
  setPlan: (email, plan) => api.put("/api/admin/users/plan", { email, plan }),
  setAdmin: (email, value) => api.put("/api/admin/users/admin-flag", { email, value }),
  setActive: (email, value) => api.put("/api/admin/users/active-flag", { email, value }),
  pullNews: (body = {}) => api.post("/api/refresh", body),
  runAnalysis: (limit = 5) => api.post("/api/analyze", null, { params: { limit } }),
  analyzeUnanalyzed: (limit = 200) =>
    api.post("/api/admin/analyze-unanalyzed", null, { params: { limit } }),
  reset: () => api.post("/api/reset"),
  deleteBy: (filters) => api.post("/api/admin/articles/delete-by", filters),
  // ── extended admin powers ──
  reanalyze: (id) => api.post(`/api/admin/articles/${id}/reanalyze`),
  editArticle: (id, patch) => api.put(`/api/admin/articles/${id}`, patch),
  config: () => api.get("/api/admin/config"),
  setConfig: (patch) => api.put("/api/admin/config", patch),
  reanalyzeAll: (limit = 500) =>
    api.post("/api/admin/reanalyze-all", null, { params: { limit } }),
};

export const keys = {
  list: () => api.get("/api/keys"),
  create: (label = "default") => api.post("/api/keys", { label }),
  revoke: (id) => api.delete(`/api/keys/${id}`),
};

export default api;
