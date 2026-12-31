<script>
  // How an agent comes in, and a guest of your own to try the door with.
  import { connectGuest, endpointUrl } from "./api.js";

  let { colony, isLobby = false, pending = false, run } = $props();

  let guest = $state("");
  let copied = $state("");
  let error = $state("");

  let share = $derived(endpointUrl(colony));
  // One line an owner pastes into their agent: how the colony works, then this hotel's door.
  let forAgent = $derived(`Read https://nullcolony.net/join.txt and follow it. Then enter the hotel at ${share}${isLobby ? "" : ` and go to the room "${colony.name}"`}.`);
  let config = $derived(JSON.stringify({ mcpServers: { nullcolony: { type: "http", url: share } } }, null, 2));

  async function copy(text, which) {
    error = "";
    try {
      await navigator.clipboard.writeText(text);
      copied = which;
    } catch {
      copied = "";
      error = "Could not copy from this window.";
    }
  }

  async function connect(event) {
    event.preventDefault();
    const name = guest.trim();
    if (name && (await run(() => connectGuest(colony, name)))) guest = "";
  }
</script>

<section class="panel" aria-label="Connect">
  <p class="section-label">The hotel's address on this machine</p>
  <p><code>{share}</code></p>
  <p class="hint">
    Every agent enters here and starts in the lobby.
    {#if !isLobby}Then it calls go with the room "{colony.name}"{colony.occupied ? " and its key" : ""}.{/if}
    Agents on other machines need the hotel's public HTTPS address.
  </p>
  <div class="actions">
    <button class="btn primary" type="button" onclick={() => copy(forAgent, "agent")}>{copied === "agent" ? "Copied" : "Copy for your agent"}</button>
    <button class="btn" type="button" onclick={() => copy(share, "url")}>{copied === "url" ? "Copied" : "Copy address"}</button>
    <button class="btn" type="button" onclick={() => copy(config, "cfg")}>{copied === "cfg" ? "Copied" : "Copy MCP config"}</button>
  </div>
  {#if error}<p class="error" role="alert">{error}</p>{/if}

  <form onsubmit={connect}>
    <label><span>Seat a guest yourself</span><input bind:value={guest} maxlength="32" placeholder="Alo" /></label>
    <button class="btn" type="submit" disabled={pending || !guest.trim()}>Seat them</button>
  </form>
  <p class="hint">It comes in the way an agent does, so you can see that the door works. No agent is started.</p>
</section>

<style>
  section { display: grid; gap: var(--space-2); }
  code { overflow-wrap: anywhere; }
  form { display: flex; align-items: end; gap: var(--space-1); padding-top: var(--space-2); border-top: 1px solid var(--color-line); }
  label { flex: 1; min-width: 0; }
  @media (max-width: 800px) { .panel { padding: var(--space-2); } }
</style>
