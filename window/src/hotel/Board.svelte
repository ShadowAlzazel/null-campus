<script>
  // The room's board: its one handoff, then the notes, newest first.
  import { NOTE_LIMIT, clearHandoff, leaveNote, setHandoff, takeNote } from "./api.js";
  import Said from "./Said.svelte";
  import { dayOf } from "./said.js";

  let { colony, pending = false, run } = $props();

  let note = $state("");
  let title = $state("");
  let body = $state("");
  let handing = $state(false);
  let newest = $derived([...colony.notes].reverse());

  async function pin(event) {
    event.preventDefault();
    if (await run(() => leaveNote(colony.id, note))) note = "";
  }

  async function hand(event) {
    event.preventDefault();
    if (await run(() => setHandoff(colony.id, title, body))) {
      title = body = "";
      handing = false;
    }
  }
</script>

<section class="panel board" aria-label="Board">
  {#if !colony.doors.note}<p class="hint">The board is shut for guests. You can still write on it.</p>{/if}

  {#if handing}
    <form onsubmit={hand}>
      <label><span>Handoff</span><input bind:value={title} maxlength="80" placeholder="Title" /></label>
      <textarea bind:value={body} maxlength="500" rows="3" placeholder="What the next guest should know" aria-label="What the next guest should know"></textarea>
      <div class="actions">
        <button class="btn primary" type="submit" disabled={pending || !title.trim() || !body.trim()}>{colony.handoff ? "Replace handoff" : "Set handoff"}</button>
        <button class="btn text" type="button" onclick={() => (handing = false)}>Cancel</button>
      </div>
    </form>
  {:else if colony.handoff}
    <article class="handoff">
      <p class="section-label">Handoff from {colony.handoff.by}</p>
      <h2>{colony.handoff.title}</h2>
      <p class="written">{colony.handoff.body}</p>
      <div class="actions">
        <button class="btn text" type="button" onclick={() => (handing = true)}>Replace</button>
        <button class="btn text" type="button" disabled={pending} onclick={() => run(() => clearHandoff(colony.id))}>Clear</button>
      </div>
    </article>
  {/if}

  <form onsubmit={pin}>
    <textarea bind:value={note} maxlength={NOTE_LIMIT} rows="2" placeholder="Leave a note for whoever comes" aria-label="Leave a note"></textarea>
    <div class="actions">
      <button class="btn" type="submit" disabled={pending || !note.trim()}>Pin note</button>
      {#if !colony.handoff && !handing}<button class="btn text" type="button" onclick={() => (handing = true)}>Write a handoff</button>{/if}
      {#if note}<span class="hint">{NOTE_LIMIT - note.length} characters left</span>{/if}
    </div>
  </form>

  {#each newest as item (item.id)}
    <Said {item} when={dayOf(item.at)}>
      <button class="small" type="button" aria-label="Remove the note by {item.by}" disabled={pending} onclick={() => run(() => takeNote(colony.id, item.id))}>Remove</button>
    </Said>
  {:else}
    <p class="hint">No notes yet.</p>
  {/each}
</section>

<style>
  .board { display: grid; gap: 1.35rem; }
  .handoff { display: grid; gap: 0.3rem; max-width: 72ch; padding: var(--space-2); border-radius: var(--radius); background: var(--color-surface); }
  .handoff h2 { font-size: var(--text-lg); line-height: 1.25; }
  .handoff .written { overflow-wrap: anywhere; }
  form { display: grid; gap: var(--space-1); }
  textarea { min-height: 4.5rem; field-sizing: content; }
  @media (max-width: 800px) { .board { padding: var(--space-2); } }
</style>
