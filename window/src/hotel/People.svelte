<script>
  // Everyone in one list: who sits here, who waits, and from the lobby, who is in the other rooms.
  import { clearSeat } from "./api.js";
  import { initials } from "./said.js";

  let { colony, elsewhere = [], pending = false, run, onOpenRoom } = $props();

  let waiting = $derived(colony.waiting ?? []);
</script>

<section class="panel people" aria-label="Guests">
  <header>
    <h2>Here now</h2>
    <p class="hint">{colony.seats.length} of {Math.max(colony.capacity || 8, colony.seats.length)} seats</p>
  </header>
  <ul>
    {#each colony.seats as seat (seat.id)}
      <li>
        <span class="coin" aria-hidden="true">{initials(seat.name)}</span><b title={seat.name}>{seat.name}</b>
        <button class="small" type="button" aria-label="Clear the seat of {seat.name}" disabled={pending} onclick={() => run(() => clearSeat(colony.id, seat.id))}>Clear seat</button>
      </li>
    {:else}
      <li class="hint">Every seat is free.</li>
    {/each}
  </ul>

  {#if waiting.length}
    <h3>Waiting for a seat</h3>
    <ul>
      {#each waiting as person (person.id)}
        <li><span class="coin" aria-hidden="true">{initials(person.name)}</span><b title={person.name}>{person.name}</b></li>
      {/each}
    </ul>
  {/if}

  {#if elsewhere.length}
    <h3>In other rooms</h3>
    <ul>
      {#each elsewhere as guest (guest.id)}
        <li>
          <span class="coin" aria-hidden="true">{initials(guest.name)}</span>
          <b title={guest.name}>{guest.name}</b>
          <button class="small room" type="button" onclick={() => onOpenRoom?.(guest.room_id)}>{guest.waiting ? "Waiting for " : ""}{guest.room}</button>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .people { display: grid; gap: var(--space-2); padding: var(--space-2) 1.25rem; }
  header { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-1); }
  h2 { font-size: var(--text-md); }
  h3 { margin: 0; font: 600 var(--text-sm)/1.3 var(--font-body); color: var(--color-muted); }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.4rem; }
  li { display: flex; align-items: center; gap: 0.6rem; min-width: 0; }
  b { flex: 1; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .small { flex: none; }
  .room { max-width: 50%; overflow-wrap: anywhere; text-align: right; }
</style>
