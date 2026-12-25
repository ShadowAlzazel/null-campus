# Backups

One encrypted file a day holds everything the buildings keep, and a copy of each Turso database you name. Each one is opened and read through before it counts, and the newest 30 are kept.

## Set it up, once

1. Make the key: `python backup.py key`. It writes `backup.env`, which git ignores. **Copy the key into your notes.** Without it no backup can be opened, and nobody can make it again.
2. In `colony.toml`, say where backups go. Pick a folder that leaves this machine by itself, such as one a cloud drive syncs. The files are encrypted, so the drive cannot read them.

   ```toml
   [backup]
   folder = "C:/Users/me/OneDrive/colony-backups"
   ```

3. For each Turso database, make a token that can only read, and put it in `backup.env` with the database's address:

   ```bash
   turso db show <database> --url
   turso db tokens create <database> --read-only
   ```

   `REGISTER_TURSO_URL` and `REGISTER_TURSO_TOKEN` are the website's database (accounts and the registry). `CONCIERGE_TURSO_URL` and `CONCIERGE_TURSO_TOKEN` are the Concierge's. Any other name works the same way.
4. Try it: `python backup.py make`, then `python backup.py check`.

From then on `python colony.py` makes one a day while it runs. When one fails it prints `NO BACKUP was made` with the reason, and tries again in an hour. Every building's `/api/summary` says when the last good one was made (`backed_up`), so a check from outside can notice when they stop.

## Put a building back

```bash
python backup.py restore null-campus-20260101T030000Z.backup restored
```

It asks for the key where there is no `backup.env`, and unpacks into a new folder, never over what is there:

| In the folder | What it is |
| --- | --- |
| `kept/` | the data folder: identities, keeper keys, rooms, boards, the office's vault |
| `databases/*.db` | each Turso database, as a SQLite file |
| `colony.toml` | the settings |

Stop `colony.py`, move the damaged data folder aside, and put `kept/` in its place. Start again. The office still opens only with its passphrase, which is in no backup.

## Put a Turso database back

```bash
turso db create <new name> --from-file restored/databases/register.db
turso db tokens create <new name>
```

Then give the site's Vercel project the new address and token, and deploy again. The old database stays as it was until you are sure.

For something that went wrong in the last hours, Turso's own restore is quicker: `turso db create <new name> --from-db <database> --timestamp <time>`. How far back it reaches depends on your plan.

## Once a month

Restore the newest one into a spare folder and look at it. A backup nobody has restored is only a hope.

## Not covered

- Buildings in containers: each has its own volume. Run `backup.py` against a volume's folder, or use the host's snapshots.
- `backup.env` itself, on purpose.
- Rooms and notes made since the last backup: up to a day of them.
