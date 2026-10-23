// Display context comes from the bank host. The backend resolves identity,
// company, permissions and professional role from the authenticated session.
export function readSessionContext(payload) {
  const source = payload && typeof payload === 'object' ? payload : {};
  const text = value => typeof value === 'string' ? value.trim().slice(0, 160) : '';
  const company = source.companyContext ?? {};
  const user = source.userContext ?? {};
  return {
    accessToken: typeof source.accessToken === 'string' ? source.accessToken : '',
    company: { name: text(company.name) },
    user: { name: text(user.name), role: text(user.role) },
    theme: ['light', 'dark'].includes(source.theme) ? source.theme : null
  };
}
