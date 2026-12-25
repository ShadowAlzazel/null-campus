<script>
  import { roman } from "../lib/roman.js";
  import { addFloor } from "./api.js";

  let { floors = [], guests = [], onOpen, onChanged } = $props();

  let floorName = $state("");
  let error = $state("");
  let pending = $state(false);

  function seated(floorId) {
    return guests.filter((guest) => guest.floor_id === floorId && !guest.waiting).length;
  }

  async function add(event) {
    event.preventDefault();
    error = "";
    pending = true;
    try {
      await addFloor(floorName);
      floorName = "";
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
    <p class="eyebrow">Directory</p>
    <h1 class="colony-name">All floors</h1>
    <p class="lede">The lobby is the first floor. The floors above it are hallways of rooms.</p>
  </div>
</header>

<section class="register-list" aria-label="Floors">
  {#each floors as floor (floor.id)}
    {#if floor.level === 1}
      <button class="hotel-row" type="button" onclick={() => onOpen(null)}>
        <span>
          <strong>{floor.lobby?.name || "Lobby"}</strong>
          <small>First floor · You enter here</small>
        </span>
        <span class="section-label">{seated(floor.id)} seated</span>
      </button>
    {:else}
      {@const count = (floor.rooms ?? []).length}
      <button class="hotel-row" type="button" onclick={() => onOpen(floor.id)}>
        <span>
          <strong>{floor.name}</strong>
          <small>Floor {roman(floor.level)} · {count} {count === 1 ? "room" : "rooms"}</small>
        </span>
        <span class="section-label">{seated(floor.id)} seated</span>
      </button>
    {/if}
  {/each}
</section>

  <form class="row-form inline" onsubmit={add}>
    <label>
      <span>Add a floor</span>
      <input bind:value={floorName} maxlength="48" placeholder="Leave blank for the next number" />
    </label>
    <button class="btn primary" type="submit" disabled={pending}>Add floor</button>
  </form>

{#if error}
  <p class="error">{error}</p>
{/if}
