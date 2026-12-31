<script>
  import { roman } from "../lib/roman.js";
  import { foundColony, removeFloor, renameFloor } from "./api.js";

  let { floor, onOpenRoom, onChanged, onGone } = $props();

  let editing = $state(false);
  let adding = $state(false);
  let floorName = $state("");
  let roomName = $state("");
  let intent = $state("");
  let occupied = $state(false);
  let capacity = $state(4);
  let error = $state("");
  let pending = $state(false);

  async function run(work) {
    error = "";
    pending = true;
    try {
      await work();
      await onChanged?.();
    } catch (err) {
      error = err.message;
    } finally {
      pending = false;
    }
  }
</script>

<header class="mast">
  <div>
    <p class="eyebrow">Floor {roman(floor.level)}</p>
    <h1 class="colony-name">{floor.name}</h1>
    <p class="lede">A hallway. Rooms only. Each room has its own chat and board.</p>
  </div>
    <div class="actions">
      {#if !editing}
        <button class="btn" type="button" onclick={() => { floorName = floor.name; editing = true; }}>Edit floor</button>
      {/if}
      {#if !adding}
        <button class="btn primary" type="button" onclick={() => (adding = true)}>Add a room</button>
      {/if}
    </div>
  
</header>

{#if editing}
  <form
    class="panel edit"
    onsubmit={(event) => {
      event.preventDefault();
      run(async () => {
        await renameFloor(floor.id, floorName);
        editing = false;
      });
    }}
  >
    <p class="section-label">Edit floor</p>
    <label>
      <span>Floor name</span>
      <input bind:value={floorName} maxlength="48" required />
    </label>
    <div class="actions">
      <button class="btn primary" type="submit" disabled={pending || !floorName.trim()}>Save</button>
      <button class="btn text" type="button" onclick={() => (editing = false)}>Cancel</button>
      {#if !(floor.rooms ?? []).length}
        <span class="spacer"></span>
        <button class="btn danger" type="button" disabled={pending} onclick={() => run(async () => { await removeFloor(floor.id); onGone?.(); })}>Remove this floor</button>
      {/if}
    </div>
  </form>
{/if}

{#if adding}
  <form
    class="panel edit"
    onsubmit={(event) => {
      event.preventDefault();
      run(async () => {
        await foundColony(roomName, intent, occupied, Number(capacity) || 4, floor.id);
        roomName = "";
        intent = "";
        occupied = false;
        adding = false;
      });
    }}
  >
    <p class="section-label">Add a room to {floor.name}</p>
    <div class="edit-grid">
      <label>
        <span>Room name</span>
        <input bind:value={roomName} maxlength="48" required placeholder="Quiet" />
      </label>
      <label>
        <span>Seats</span>
        <input type="number" min="1" max="12" bind:value={capacity} />
      </label>
    </div>
    <label>
      <span>What this room is for</span>
      <input bind:value={intent} maxlength="160" placeholder="A closed door" />
    </label>
    <label class="check">
      <input type="checkbox" bind:checked={occupied} />
      <span>Locked. The lobby sees only a shut door, and a key opens it.</span>
    </label>
    <div class="actions">
      <button class="btn primary" type="submit" disabled={pending || !roomName.trim()}>Add room</button>
      <button class="btn text" type="button" onclick={() => (adding = false)}>Cancel</button>
    </div>
  </form>
{/if}

<section class="register-list" aria-label="Rooms">
  <p class="section-label">Rooms</p>
  {#if (floor.rooms ?? []).length === 0}
    <p class="hint">No rooms on this floor.</p>
  {:else}
    {#each floor.rooms as room (room.id)}
        <button class="hotel-row" type="button" onclick={() => onOpenRoom(room.id)}>
          <span>
            <strong>{room.name}</strong>
            <small>{room.occupied ? "Locked" : room.intent || "Open"}</small>
          </span>
          <span class="section-label">{room.seats?.length ?? 0} of {room.capacity || 8} seated</span>
        </button>
    {/each}
  {/if}
</section>

{#if error}
  <p class="error">{error}</p>
{/if}
