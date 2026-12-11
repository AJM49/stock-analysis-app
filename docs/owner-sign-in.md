# Owner sign-in

Research remains available without an app login. Portfolio, saved watchlist, Diagnostics and Paper Trading share one database and are restricted to one verified Google account. If sign-in isn't configured, private views stay locked. This release does not migrate or delete data.

## Configure on Streamlit Community Cloud

1. In Google Auth Platform, follow [Streamlit's Google setup guide](https://docs.streamlit.io/develop/tutorials/authentication/google). Create a Web application OAuth client and use the live app URL with `/oauth2callback` as its authorized redirect URI. If the OAuth app is in testing, authorize only the owner as a test user.
2. Generate a random cookie secret locally, for example with `python -c 'import secrets; print(secrets.token_hex(32))'`. Do not share the output or put it in Git.
3. In Streamlit Community Cloud, open the app's Settings → Secrets. Keep the existing database and data provider values. Add `OWNER_EMAIL` at the top level before any section headers, and append the new `[auth]` section (or edit the existing one). Enter real values only in the secrets editor.

```toml
OWNER_EMAIL = "owner@example.com"

[auth]
redirect_uri = "https://ajm49appio-7wf27c54dht8q23cmhftst.streamlit.app/oauth2callback"
cookie_secret = "REPLACE_WITH_RANDOM_SECRET"
client_id = "REPLACE_WITH_GOOGLE_OAUTH_CLIENT_ID"
client_secret = "REPLACE_WITH_GOOGLE_OAUTH_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

4. Confirm signed-out Research works and each private view shows a lock notice. Select **Owner sign-in** and verify the intended account opens Portfolio and Paper Trading. Check a different account cannot open either. Confirm signing out removes access. Use read-only checks on production.

For local development, put the same settings in the untracked `.streamlit/secrets.toml` and configure the local callback on the OAuth client if needed. Do not remove the access check for local testing. To revoke owner access, remove the owner email or change the cookie secret. Rotate the Google client secret with Google if it was exposed.
