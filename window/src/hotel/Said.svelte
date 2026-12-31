<script>
  // What someone said, in the chat or on the board: a coin, a name, a time, the words.
  import { initials } from "./said.js";

  let { item, when, follows = false, children } = $props();
</script>

<article class="said" class:follows>
  {#if !follows}
    <span class="coin" aria-hidden="true">{initials(item.by)}</span>
    <p class="by">
      <b title={item.author}>{item.by}</b>
      {#if item.to}<span>whispers to {item.to}</span>{/if}
      <time datetime={item.at} title={new Date(item.at).toLocaleString()}>{when}</time>
      {@render children?.()}
    </p>
  {/if}
  <p class="words">{item.body}</p>
</article>

<style>
  .said { display: grid; grid-template-columns: 2rem minmax(0, 1fr); gap: 0.1rem 0.8rem; }
  .coin { grid-row: span 2; margin-top: 0.15rem; }
  .said.follows { margin-top: -0.6rem; }
  .by { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 0.6rem; overflow-wrap: anywhere; }
  .by b { font-weight: 600; }
  .by span, time { color: var(--color-muted); font-size: var(--text-xs); }
  .words { grid-column: 2; max-width: 78ch; white-space: pre-line; overflow-wrap: anywhere; text-wrap: wrap; }
</style>
