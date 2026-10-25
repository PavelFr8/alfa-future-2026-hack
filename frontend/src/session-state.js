// Ignore responses belonging to a session or history request that is no longer current.
export function createSessionGuard() {
  let epoch = 0;
  let request = 0;
  return {
    reset() { epoch += 1; request += 1; },
    ticket() {
      const capturedEpoch = epoch;
      const capturedRequest = ++request;
      return () => capturedEpoch === epoch && capturedRequest === request;
    },
  };
}
