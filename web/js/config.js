// Settings now come from the server (GET /api/config): admins change them in the app, not in code.
// The values below are only placeholders until the server answers.
export const CONFIG = {
  emails: { notFullyLoadedPhoto: { to: [] } },
  emailMode: "redirect",
  emailRedirectTo: "",
  intakeMode: "off",
  longEmptyingHours: 4,
  pollSeconds: 60, // fallback refresh while live updates are connected
  offlinePollSeconds: 15, // refresh while live updates are not connected
  kioskPollSeconds: 10,
  forwarders: [],
  defaultForwarder: "ANCOTRANS",
  defaultPoPrefix: "PODK",
  notesSuggestions: [],
  loadingTypes: [],
  emptyingMethods: [],
  maxPeople: 9,
  kioskColumns: [],
  documentationUrl: "",
};

export async function loadConfig(api) {
  Object.assign(CONFIG, await api("/api/config"));
}
