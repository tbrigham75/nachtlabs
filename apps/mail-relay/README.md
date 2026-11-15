# Mail relay (host service)

Host-side HTTP relay that lets containers (the worker) send real email through
the Composio Gmail CLI without shipping SMTP creds or a Composio token into
any image.

## How it works
- Worker POSTs `{recipient, subject, body}` to `http://172.19.0.1:8791/send`
  (docker bridge IP) with `Authorization: Bearer <token>`.
- Relay shells out to the Composio CLI on the host and returns the send id.
- Wrong/missing token → `401`.

## Token
The bearer token lives in a 600 file OUTSIDE the repo —
`/home/tom/.hermes/secrets/nachtlabs-relay-token` — referenced by
`NL_RELAY_TOKEN_FILE` in `env`. The worker reads the same file, mounted
read-only as `/etc/relay-token` (see compose.yaml). Never commit the token.

## Running
Systemd unit on the host: `nachtlabs-mail-relay.service`
(EnvironmentFile=`apps/mail-relay/env`, Restart=on-failure, enabled at boot).

    systemctl status nachtlabs-mail-relay
    curl -s http://127.0.0.1:8791/health

## Test
    TOK=$(cat /home/tom/.hermes/secrets/nachtlabs-relay-token)
    curl -s -X POST http://127.0.0.1:8791/send \
      -H "Content-Type: application/json" -H "Authorization: Bearer $TOK" \
      -d '{"recipient":"brighamt@gmail.com","subject":"test","body":"ok"}'
