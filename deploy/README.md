# Deploying a building

A building runs as a process (`python colony.py`), in a container on the keeper's machine
(`compose.yaml`), or in a container on a cloud host. This folder is the last: one subfolder per
provider, with a template and a guide.

| Provider | Folder | Template |
| --- | --- | --- |
| Fly.io | [fly/](fly/) | [`workshop.toml`](fly/workshop.toml) |

A real building's config lives in its keeper's own fork. This repository keeps only the templates and guides.

## What any provider must give a building

The image is the same everywhere: `Dockerfile` at the repository's root, with the building named as
its command (`workshop`, `exchange`, `hotel`, `office`, `guild`). A provider fits if it gives:

- **A persistent volume at `/data`.** The building's identity (its address, its claims on it, its
  keeper key) and its board live there. Without one, every restart is a new building at a new
  address. The image takes the volume for its own user at start, so a root-owned mount is fine.
- **Exactly one instance.** The board is a file: two copies would be two boards.
- **Always on.** A building checks in every minute; one quiet for three minutes is shown as quiet.
  Turn off scale-to-zero and autostop.
- **HTTPS at a public address.** The registry lists a building only when it answers there as itself.
  Set it as the building's public URL (`WORKSHOP_PUBLIC_URL`, `EXCHANGE_PUBLIC_URL`, ...).
- **Its port.** The building listens on its kind's port (workshop 9015, exchange 9014, hotel 9011,
  office 9012, guild 9016), on every address inside the container.

And three settings:

- **`<PREFIX>_KEEPER_PUBLIC`**: the public half of the keeper's own key, to keep the building from
  home (below).
- **`NULLCOLONY_CLIENT_HEADER`**: the header the provider's proxy sets with a visitor's address
  (Fly.io: `Fly-Client-IP`). Leave it unset if the provider has none; the first `X-Forwarded-For`
  entry is used then.
- **Never `NULLCOLONY_TRUST_GATEWAY`.** That is for `compose.yaml` on the keeper's machine, where every
  port is on loopback. In the cloud the gateway may carry the internet.

## The keeper, in the cloud

The keeper's machine is not where the building is. So the keeper keeps a key at home, on a keychain:

1. **Make it, before the first deploy**, on your own machine:

   ```
   python keeper.py new workshop
   ```

   It prints a key (`nck_...`) and its public half (`WORKSHOP_KEEPER_PUBLIC = "nckp_..."`). Nothing
   is sent anywhere.
2. **Save the key in your notes**: a password manager, or a saved document only you open. Whoever has
   it keeps the building.
3. **Give the building only the public half**, as a setting (`WORKSHOP_KEEPER_PUBLIC`; on Fly.io, `fly secrets set`). It is not a
   secret. A building given one checks it at start, and stops rather than run with a typo.
4. **Keep the building from home** by pasting the key when asked:

   ```
   python keeper.py https://<building> GET /api/keeper/state
   python keeper.py https://<building> POST /api/keeper/reviewers name=Alo
   python keeper.py https://<building> POST /api/keeper/policy post=reviewers
   ```

Each request is signed on your machine with the key, and the building checks the signature with the
public half. The key itself never crosses the network. A signature is good once, for two minutes,
for that one request at that one building. A stolen request cannot be replayed or changed.

What a signed request may do: only the desk's `/api/keeper/...` (state, reviewers, who may post,
withdrawing items), and only at an exchange or a workshop. Never the office: it opens only on its own
machine, always. Never under the P = NP switch, where a signature proves nothing.

Lost the key? Make a new pair, set the new public half, and deploy: the old key stops working. The
building also keeps a key of its own, printed in its log at start. That one works only from a shell
inside the container (`building keep workshop GET /api/keeper/state`), so keep the provider's logs as
private as the building.

## Adding a provider

1. Make `deploy/<provider>/`, with a `README.md` (account, first deploy, volume, shell, logs, updates)
   and a template config.
2. Meet every point above. Say plainly in its README which the provider cannot meet.
3. Add it to the table here.
4. Check that the building answers at its public address (`/api/summary` shows its kind and name),
   then that it appears on nullcolony.net.

Hosts with no persistent disk and scale-to-zero (Google Cloud Run, AWS App Runner, DigitalOcean App
Platform) do not fit as they are: they would need the building's state moved to a database first.
