// Cognito pre-sign-up trigger: only addresses at exactly @ALLOWED_EMAIL_DOMAIN may sign up (or be admin-created).
// It never sets autoConfirmUser / autoVerifyEmail: the user must still enter the code Cognito emails, which is what
// proves they own the inbox. Auto-verifying here would let anyone register any @domain address they do not own.
const ALLOWED = (process.env.ALLOWED_EMAIL_DOMAIN || "").trim().toLowerCase();

// Exported for unit tests. Exact, case-insensitive match on the part after the single "@".
// Rejects lookalikes (evil<domain>), subdomains (x.<domain>), suffix tricks (<domain>.evil.com), quoted/odd local parts.
export function isAllowed(email, allowed = ALLOWED) {
  if (!allowed || typeof email !== "string") return false;
  const e = email.trim().toLowerCase();
  if (/[\s"\\(),:;<>[\]]/.test(e)) return false;
  const parts = e.split("@");
  if (parts.length !== 2) return false;
  const [local, domain] = parts;
  if (!/^[a-z0-9._%+-]{1,64}$/.test(local) || local.startsWith(".") || local.endsWith(".") || local.includes("..")) return false;
  return domain === allowed;
}

export const handler = async (event) => {
  const email = event?.request?.userAttributes?.email;
  if (!isAllowed(email)) {
    // Never log the address itself (AGENTS.md: no emails in logs); the trigger source is enough to debug.
    console.log(JSON.stringify({ decision: "reject", trigger: event?.triggerSource }));
    throw new Error(`Sign-up is limited to @${ALLOWED} email addresses.`);
  }
  console.log(JSON.stringify({ decision: "allow", trigger: event?.triggerSource }));
  // Explicitly leave confirmation/verification to the emailed code.
  event.response.autoConfirmUser = false;
  event.response.autoVerifyEmail = false;
  event.response.autoVerifyPhone = false;
  return event;
};
