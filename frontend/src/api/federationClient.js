import { appParams } from '@/lib/app-params';

const TOKEN_STORAGE_KEY = 'federation_access_token';

const trimSlash = (value = '') => value.replace(/\/+$/, '');
const encode = (value) => encodeURIComponent(String(value));

const getStoredToken = () => {
  if (typeof window === 'undefined') return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY) || window.localStorage.getItem('access_token') || null;
};

const WRITE_TOKEN_STORAGE_KEY = 'federation_write_token';

// PRII_WRITE_TOKEN, kept in its own slot. AuthContext clears the *access* token
// whenever /api/auth/me 401s — which it always does in diagnostic mode — so a
// write token stored alongside it would be discarded before the first request.
export const getWriteToken = () => {
  if (typeof window === 'undefined') return null;
  return window.localStorage.getItem(WRITE_TOKEN_STORAGE_KEY) || null;
};

export const setWriteToken = (token) => {
  if (typeof window === 'undefined') return;
  if (token) window.localStorage.setItem(WRITE_TOKEN_STORAGE_KEY, token);
  else window.localStorage.removeItem(WRITE_TOKEN_STORAGE_KEY);
};

const setStoredToken = (token) => {
  if (typeof window === 'undefined') return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    window.localStorage.setItem('access_token', token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    window.localStorage.removeItem('access_token');
    window.localStorage.removeItem('token');
  }
};

const normalizeError = async (response) => {
  let data = null;
  let message = response.statusText || 'Request failed';
  try {
    data = await response.json();
    message = data?.detail || data?.message || data?.error || message;
  } catch {
    try {
      const text = await response.text();
      if (text) message = text;
    } catch {
      // no body
    }
  }
  const error = new Error(message);
  error.status = response.status;
  error.data = data;
  return error;
};

async function request(path, options = {}) {
  const baseUrl = trimSlash(options.baseUrl || appParams.apiBaseUrl || '/api');
  // Write token last: it only applies once no session token is in play, which is
  // exactly the diagnostic-mode case the write guard exists for.
  const token = options.token ?? appParams.token ?? getStoredToken()
    ?? appParams.writeToken ?? getWriteToken();
  const headers = new Headers(options.headers || {});

  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${baseUrl}${path}`, {
    method: options.method || 'GET',
    headers,
    body: options.body instanceof FormData ? options.body : options.body ? JSON.stringify(options.body) : undefined,
    credentials: options.credentials || 'include',
    signal: options.signal,
  });

  if (!response.ok) throw await normalizeError(response);
  if (response.status === 204) return null;

  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) return response.json();
  return response.text();
}

const queryString = (params = {}) => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  });
  const qs = search.toString();
  return qs ? `?${qs}` : '';
};

const entityClient = (entityName) => ({
  list: (sort, limit) => request(`/entities/${encode(entityName)}${queryString({ sort, limit })}`),
  filter: (filters = {}, sort, limit) => request(`/entities/${encode(entityName)}/filter`, {
    method: 'POST',
    body: { filters, sort, limit },
  }),
  get: (id) => request(`/entities/${encode(entityName)}/${encode(id)}`),
  create: (data) => request(`/entities/${encode(entityName)}`, { method: 'POST', body: data }),
  bulkCreate: (items) => request(`/entities/${encode(entityName)}/bulk`, { method: 'POST', body: { items } }),
  update: (id, data) => request(`/entities/${encode(entityName)}/${encode(id)}`, { method: 'PATCH', body: data }),
  delete: (id) => request(`/entities/${encode(entityName)}/${encode(id)}`, { method: 'DELETE' }),
});

const entities = new Proxy({}, {
  get: (_target, entityName) => entityClient(entityName),
});

const auth = {
  me: () => request('/auth/me'),
  isAuthenticated: () => Boolean(appParams.token || getStoredToken()),
  setToken: setStoredToken,
  loginViaEmailPassword: async (email, password) => {
    const result = await request('/auth/login', { method: 'POST', body: { email, password } });
    if (result?.access_token || result?.token) setStoredToken(result.access_token || result.token);
    return result;
  },
  loginWithProvider: (provider, redirectPath = '/') => {
    const baseUrl = trimSlash(appParams.apiBaseUrl || '/api');
    const redirect = new URL(redirectPath, window.location.origin).toString();
    window.location.href = `${baseUrl}/auth/${encode(provider)}/login${queryString({ redirect })}`;
  },
  register: (payload) => request('/auth/register', { method: 'POST', body: payload }),
  verifyOtp: async (payload) => {
    const result = await request('/auth/verify-otp', { method: 'POST', body: payload });
    if (result?.access_token || result?.token) setStoredToken(result.access_token || result.token);
    return result;
  },
  resendOtp: (email) => request('/auth/resend-otp', { method: 'POST', body: { email } }),
  resetPasswordRequest: (email) => request('/auth/password/reset-request', { method: 'POST', body: { email } }),
  resetPassword: (payload) => request('/auth/password/reset', { method: 'POST', body: payload }),
  logout: (redirectUrl) => {
    setStoredToken(null);
    if (redirectUrl) {
      const baseUrl = trimSlash(appParams.apiBaseUrl || '/api');
      window.location.href = `${baseUrl}/auth/logout${queryString({ redirect: redirectUrl })}`;
    }
  },
  redirectToLogin: (redirectUrl = window.location.href) => {
    window.location.href = `/login${queryString({ redirect: redirectUrl })}`;
  },
};

const functions = {
  invoke: (name, payload = {}) => request(`/functions/${encode(name)}/invoke`, { method: 'POST', body: payload }),
};

const integrations = {
  Core: {
    InvokeLLM: (payload) => request('/integrations/llm/invoke', { method: 'POST', body: payload }),
    SendEmail: (payload) => request('/integrations/email/send', { method: 'POST', body: payload }),
    ExtractDataFromUploadedFile: (payload) => request('/integrations/extract-uploaded-file', { method: 'POST', body: payload }),
    UploadFile: ({ file, ...rest }) => {
      const form = new FormData();
      form.append('file', file);
      Object.entries(rest).forEach(([key, value]) => form.append(key, value));
      return request('/files/upload', { method: 'POST', body: form });
    },
  },
};

const agents = {
  listConversations: (params = {}) => request(`/agents/conversations${queryString(params)}`),
  getConversation: (id) => request(`/agents/conversations/${encode(id)}`),
  createConversation: (payload) => request('/agents/conversations', { method: 'POST', body: payload }),
  addMessage: (conversation, payload) => {
    const id = typeof conversation === 'string' ? conversation : conversation?.id;
    return request(`/agents/conversations/${encode(id)}/messages`, { method: 'POST', body: payload });
  },
  subscribeToConversation: (conversationId, onMessage) => {
    if (typeof EventSource === 'undefined' || !conversationId) return () => {};
    const baseUrl = trimSlash(appParams.apiBaseUrl || '/api');
    const source = new EventSource(`${baseUrl}/agents/conversations/${encode(conversationId)}/events`, { withCredentials: true });
    source.onmessage = (event) => {
      try { onMessage(JSON.parse(event.data)); } catch { onMessage(event.data); }
    };
    source.onerror = () => source.close();
    return () => source.close();
  },
};

const connectors = {
  getConnection: (name) => request(`/connectors/${encode(name)}/connection`),
};

const flightCorpusV4 = {
  status: () => request('/flight-corpus/v4/status'),
  artifactMembers: () => request('/flight-corpus/v4/artifact-members'),
  deepInterface: () => request('/flight-corpus/v4/deep-interface'),
  routeFamilyRecurrence: (params = {}) => request(`/flight-corpus/v4/route-family-recurrence${queryString(params)}`),
  airportEdgeRecurrence: (params = {}) => request(`/flight-corpus/v4/airport-edge-recurrence${queryString(params)}`),
  familyProvenance: () => request('/flight-corpus/v4/family-provenance'),
};

const flightAcquisition = {
  p1Status: () => request('/flight-acquisition/p1/status'),
};

const flightCorpusArchive = {
  listSnapshots: () => request('/flight-corpus/archive/snapshots'),
  getSnapshot: (snapshotId) => request(`/flight-corpus/archive/snapshots/${encode(snapshotId)}`),
  getCoverage: (snapshotId, params = {}) => request(
    `/flight-corpus/archive/snapshots/${encode(snapshotId)}/coverage${queryString(params)}`
  ),
  persistSnapshot: (payload) => request('/flight-corpus/archive/snapshots', {
    method: 'POST',
    body: payload,
  }),
};

// Imported track files (CSV/KML/KMZ/GPX): parsed and stored server-side, see
// server/backend/track_import_router.py. The two URLs are plain GETs, used for
// downloads.
const apiUrl = (path) => `${trimSlash(appParams.apiBaseUrl || '/api')}${path}`;
const importedTracks = {
  list: () => request('/tracks/imported'),
  get: (importId) => request(`/tracks/imported/${encode(importId)}`),
  // payload: { source_bytes_base64, source_filename }
  importFile: (payload) => request('/tracks/imported', { method: 'POST', body: payload }),
  refreshCandidates: () => request('/tracks/imported/bindings/refresh', { method: 'POST' }),
  geojsonUrl: (importId) => apiUrl(`/tracks/imported/${encode(importId)}.geojson`),
  sourceUrl: (importId) => apiUrl(`/tracks/imported/${encode(importId)}/source`),
};

const spaceTrack = {
  status: () => request('/space-track/status'),
  objects: () => request('/space-track/objects'),
  reentry: () => request('/space-track/reentry'),
  skyTargets: (params = {}) => request(`/space-track/sky/targets${queryString(params)}`),
  skyRecommend: (params = {}) => request(`/space-track/sky/recommend${queryString(params)}`),
  skyChart: (params = {}) => request(`/space-track/sky/chart${queryString(params)}`),
};

const skyCameras = {
  list: (params = {}) => request(`/sky-cameras${queryString(params)}`),
  coverage: () => request('/sky-cameras/coverage'),
  // formData: a FormData built by the Contribute dialog (link or video file).
  submit: (formData) => request('/sky-cameras/submissions', { method: 'POST', body: formData }),
  submissions: (status = 'pending') => request(`/sky-cameras/submissions${queryString({ status })}`),
  decide: (id, decision, note) => request(`/sky-cameras/submissions/${encode(id)}/decision`, {
    method: 'POST',
    body: { decision, note: note || undefined },
  }),
};

const satim = {
  // formData: the image in 'file' and an optional 'roi' ("x0,y0,x1,y1").
  traceDirtPaths: (formData) => request('/satim/dirt-paths', { method: 'POST', body: formData }),
  sceneSweepStatus: () => request('/satim/scene-sweep/status'),
  // formData: one image in 'file', and optional 'result' (saved JSON), 'registration'
  // and 'control_points' (JSON: two of { x, y, lat, lon }).
  sweepScene: (formData) => request('/satim/scene-sweep', { method: 'POST', body: formData }),
};

const system = {
  publicSettings: () => request('/apps/public-settings').catch(() => ({
    id: appParams.appId,
    public_settings: { requires_auth: Boolean(appParams.requireAuth) },
  })),
};

export const federation = {
  app: { id: appParams.appId, programId: appParams.programId },
  auth,
  entities,
  functions,
  integrations,
  agents,
  connectors,
  asServiceRole: { entities, connectors },
  system,
  flightCorpusV4,
  spaceTrack,
  skyCameras,
  satim,
  flightCorpusArchive,
  flightAcquisition,
  importedTracks,
  request,
};
