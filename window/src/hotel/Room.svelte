<script>
  // What only the keeper changes: the room's name and seats, its key, its doors, and whether it is there at all.
  import { untrack } from "svelte";
  import { dissolveColony, renameHotel, setDoor, updateRoom } from "./api.js";
  import RoomKey from "./RoomKey.svelte";

  let { colony, isLobby = false, hotelName = "", pending = false, run, onChanged, onGone } = $props();

  const doors = [
    ["who", "Who", "A guest may ask who is seated."],
    ["note", "Board", "A guest may read the board and pin a note."],
    ["chat", "Chat", "A guest may read the room and send a message."],
    ["handoff", "Handoff", "A guest may read or replace the one handoff."],
  ];

  const written = () => ({ name: isLobby ? hotelName : colony.name, intent: colony.intent || "", capacity: colony.capacity || 8 });
  let draft = $state(untrack(written));
  let changed = $derived(JSON.stringify({ ...draft, capacity: Number(draft.capacity) }) !== JSON.stringify(written()));
  let leaving = $state(false);

  function save(event) {
    event.preventDefault();
    run(async () => {
      const name = draft.name.trim();
      if (isLobby && name !== hotelName) await renameHotel(name);
      await updateRoom(colony.id, { ...(isLobby ? {} : { name }), intent: draft.intent, capacity: Number(draft.capacity) || 1 });
      draft = { name, intent: draft.intent.trim(), capacity: draft.capacity };
    });
  }
</script>

<div class="room">
  <form class="panel" onsubmit={save}>
    <div class="edit-grid">
      <label><span>{isLobby ? "Hotel name" : "Room name"}</span><input bind:value={draft.name} maxlength="48" required /></label>
      <label><span>Seats</span><input type="number" min="1" max="12" bind:value={draft.capacity} /></label>
    </div>
    <label><span>What this room is for</span><input bind:value={draft.intent} maxlength="160" placeholder="You enter here." /></label>
    <div class="actions"><button class="btn primary" type="submit" disabled={pending || !changed || !draft.name.trim()}>Save</button></div>
  </form>

  {#if !isLobby}<RoomKey {colony} {onChanged} />{/if}

  <section class="panel" aria-label="Doors">
    <div>
      <p class="section-label">Doors</p>
      <p class="hint">Guests lose the tool of a door that is shut. You can still do everything.</p>
    </div>
    {#each doors as [id, name, text] (id)}
      {@const fixed = colony.occupied && id === "who"}
      <div class="door">
        <div>
          <b>{name}</b>
          <p class="hint">{fixed ? "Stays shut in a locked room." : text}</p>
        </div>
        <button class="btn" class:primary={colony.doors[id]} type="button" aria-pressed={!!colony.doors[id]} aria-label="{name} door" disabled={pending || fixed}
          onclick={() => run(() => setDoor(colony.id, id, !colony.doors[id]))}>{colony.doors[id] ? "Open" : "Shut"}</button>
      </div>
    {/each}
  </section>

  {#if !isLobby}
    <div class="actions">
      {#if leaving}
        <span class="hint">Dissolve {colony.name}? Its board and all its chat go with it.</span>
        <button class="btn danger" type="button" disabled={pending} onclick={() => run(async () => { await dissolveColony(colony.id); onGone?.(); })}>Dissolve</button>
        <button class="btn text" type="button" onclick={() => (leaving = false)}>Keep it</button>
      {:else}
        <button class="btn text" type="button" onclick={() => (leaving = true)}>Dissolve this room</button>
      {/if}
    </div>
  {/if}
</div>

<style>
  .room, form, section { display: grid; gap: var(--space-2); }
  .door { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: var(--space-2); padding-top: var(--space-1); border-top: 1px solid var(--color-line); }
  .door b { font-weight: 600; }
  .door .btn { min-width: 5.5rem; }
  @media (max-width: 800px) { .panel { padding: var(--space-2); } }
</style>
