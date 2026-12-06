# 011 · Browser sessions and guided onboarding

M1 already accepts bearer access tokens, and M2 owns identity, password hashing and user data. The browser needs to recover an authenticated session after refresh and to invalidate it on logout.

Reuse the existing signed access token in a host-only, Secure, HttpOnly, SameSite=Strict cookie. Browser mutations require a same-origin fetch with a custom header. Keep the bearer API available for clients that set Authorization explicitly. A signed-out token's digest and expiry are recorded in M2 PostgreSQL. This keeps revocation effective across service restarts. Redis continues to enforce shared request limits.

M2 stores the completed interests and skills step as a draft against the account. The final profile write clears the draft in the same transaction. Existing profiles count as completed onboarding. The draft remains outside evaluation inputs until the final save.

This requires migration 0007 before rollout, stable signing configuration, and a same-origin HTTPS deployment. Access tokens expire at the existing TTL. A browser that loses its session signs in again and resumes from its last saved step.
