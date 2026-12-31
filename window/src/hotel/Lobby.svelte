<script>
  // A room, the lobby among them: its talk first, then its board, what the keeper sets, and how to bring an agent.
  import Board from "./Board.svelte";
  import Chat from "./Chat.svelte";
  import Connect from "./Connect.svelte";
  import People from "./People.svelte";
  import Room from "./Room.svelte";

  let { colony, isLobby = false, hotelName = "", floorName = "", guests = [], onOpenRoom, onGone, onChanged } = $props();

  let tab = $state("");
  let error = $state("");
  let pending = $state(false);

  let elsewhere = $derived(isLobby ? guests.filter((guest) => guest.room_id !== colony.id) : []);
  let tabs = $derived([
    ["", "Chat", 0],
    ["board", "Board", colony.notes.length + (colony.handoff ? 1 : 0)],
    ["guests", "Guests", colony.seats.length + (colony.waiting ?? []).length + elsewhere.length],
    ["room", "Room", 0],
    ["connect", "Connect", 0],
  ]);
  let shut = $derived(["note", "chat", "handoff"].filter((door) => !colony.doors[door]).map((door) => ({ note: "board", chat: "chat", handoff: "handoff" })[door]));

  // Whether it was done, so that a form keeps its words when it was not.
  async function run(work) {
    error = "";
    pending = true;
    try {
      await work();
      await onChanged?.();
      return true;
    } catch (err) {
      error = err.message;
      return false;
    } finally {
      pending = false;
    }
  }
</script>

<header>
  <p class="eyebrow">{isLobby ? "First floor" : floorName}</p>
  <h1>{colony.name}</h1>
  {#if colony.intent}<p class="intent">{colony.intent}</p>{/if}
  {#if colony.occupied || shut.length}
    <p class="hint">{colony.occupied ? "Locked: the lobby cannot see who is inside. " : ""}{shut.length ? `Shut for guests: ${shut.join(", ")}.` : ""}</p>
  {/if}
</header>

<nav class="tabs" aria-label="In this room">
  {#each tabs as [id, name, count] (id)}
    <button type="button" class:here={tab === id} class:narrow={id === "guests"} class:first={!id} aria-current={tab === id ? "true" : undefined}
      onclick={() => { tab = id; error = ""; }}>{name}{#if count}<small>{count}</small>{/if}</button>
  {/each}
</nav>

{#if error}<p class="error" role="alert">{error}</p>{/if}

<div class="stage" class:guests={tab === "guests"}>
  <div class="work">
    {#if tab === "board"}
      <Board {colony} {pending} {run} />
    {:else if tab === "room"}
      <Room {colony} {isLobby} {hotelName} {pending} {run} {onChanged} {onGone} />
    {:else if tab === "connect"}
      <Connect {colony} {isLobby} {pending} {run} />
    {:else}
      <Chat {colony} {pending} {run} />
    {/if}
  </div>
  <aside><People {colony} {elsewhere} {pending} {run} {onOpenRoom} /></aside>
</div>

<style>
  h1 { font-size: 2.1rem; line-height: 1.1; overflow-wrap: anywhere; }
  .eyebrow { margin-bottom: 0.3rem; }

  .tabs { display: flex; gap: 1.75rem; margin: var(--space-1) 0 var(--space-2); border-bottom: 1px solid var(--color-line); }
  .tabs button { min-height: 2.75rem; padding: 0; border: 0; background: none; color: var(--color-muted); font: 500 1rem/1 var(--font-display); letter-spacing: 0.04em; }
  .tabs button:hover { color: var(--color-ink); }
  .tabs button.here { color: var(--color-ink); font-weight: 600; box-shadow: inset 0 -2.5px var(--jade-mid); }
  .tabs small { margin-left: 0.4rem; font: 500 var(--text-xs)/1 var(--font-body); letter-spacing: 0; color: var(--color-muted); }
  .error { margin-bottom: var(--space-1); }

  .stage { display: grid; grid-template-columns: minmax(0, 1fr) 16.5rem; gap: var(--space-3); align-items: start; }

  /* Wide, the guests stand beside everything, so their tab is not needed; Chat is what shows with them. */
  @media (min-width: 801px) {
    .tabs .narrow { display: none; }
    .tabs:has(.narrow.here) .first { color: var(--color-ink); font-weight: 600; box-shadow: inset 0 -2.5px var(--jade-mid); }
  }

  @media (max-width: 800px) {
    h1 { font-size: 1.6rem; }
    .tabs { justify-content: space-between; gap: 0.4rem; }
    .tabs button { font-size: 0.9rem; letter-spacing: 0; }
    .tabs small { margin-left: 0.2rem; }
    .stage { grid-template-columns: minmax(0, 1fr); }
    .stage > aside, .stage.guests > .work { display: none; }
    .stage.guests > aside { display: block; }
  }
</style>
