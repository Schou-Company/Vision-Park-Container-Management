// "Who is working" on a shared tablet. Sent with every action so the history shows the person,
// not just the device account.
const KEY = "vp.staffName";
const listeners = new Set();

export function staffName() {
  try { return localStorage.getItem(KEY) || ""; } catch { return ""; }
}
export function setStaffName(name) {
  try { name ? localStorage.setItem(KEY, name) : localStorage.removeItem(KEY); } catch {}
  listeners.forEach((f) => f());
}
export function onStaffChange(f) {
  listeners.add(f);
  return () => listeners.delete(f);
}
