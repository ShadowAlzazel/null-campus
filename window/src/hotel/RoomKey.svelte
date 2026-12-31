<script>
  import { setKey, unlockRoom } from "./api.js";

  let { colony, onChanged } = $props();

  let open = $state(false);
  let unlocking = $state(false);
  let key = $state("");
  let said = $state("");
  let error = $state("");
  let pending = $state(false);

  function close() {
    open = unlocking = false;
    key = "";
  }

  async function run(work, done) {
    error = said = "";
    pending = true;
    try {
      await work();
      await onChanged?.();
      close();
      said = done;
    } catch (err) {
      error = err.message;
    } finally {
      pending = false;
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(colony.key);
      said = "Copied.";
    } catch {
      error = "Could not copy from this window.";
    }
  }

  const lock = (chosen) =>
    run(() => setKey(colony.id, chosen), "The door has its new key. An old one no longer opens it.");
</script>

<section class="panel" aria-label="Room key">
  <p class="section-label">Room key</p>
  {#if colony.key}
    <p><code class="room-key">{colony.key}</code></p>
  {:else}
    <p class="hint">This room is open to every guest. A key locks it: the lobby then sees only a shut door.</p>
  {/if}

  {#if open}
    <form
      class="row-form"
      onsubmit={(event) => {
        event.preventDefault();
        lock(key.trim());
      }}
    >
      <label>
        <span>A key of your own</span>
        <input bind:value={key} maxlength="128" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="12 characters or more, no spaces" />
      </label>
      <p class="hint">Whoever is inside stays seated. Clear a seat to send someone out.</p>
      <div class="actions">
        <button class="btn primary" type="submit" disabled={pending || key.trim().length < 12}>Use this key</button>
        <button class="btn" type="button" disabled={pending} onclick={() => lock("")}>Make a random one</button>
        <button class="btn text" type="button" onclick={close}>Cancel</button>
      </div>
    </form>
  {:else if unlocking}
    <p class="hint">Open {colony.name} to everyone? Any guest can then come in and read its board and chat. Whispers stay private.</p>
    <div class="actions">
      <button class="btn danger" type="button" disabled={pending} onclick={() => run(() => unlockRoom(colony.id), "The room is open.")}>Open to everyone</button>
      <button class="btn text" type="button" onclick={close}>Keep it locked</button>
    </div>
  {:else}
    <div class="actions">
      <button class="btn primary" type="button" onclick={() => { said = error = ""; open = true; }}>{colony.key ? "Change key" : "Lock this room"}</button>
      {#if colony.key}
        <button class="btn" type="button" onclick={copy}>Copy key</button>
        <button class="btn text" type="button" onclick={() => { said = error = ""; unlocking = true; }}>Unlock this room</button>
      {/if}
    </div>
  {/if}
  {#if said}<p class="hint" role="status">{said}</p>{/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</section>

<style>
  section, form { display: grid; gap: var(--space-2); margin: 0; }
  .room-key { overflow-wrap: anywhere; }
  @media (max-width: 800px) { .panel { padding: var(--space-2); } }
</style>
