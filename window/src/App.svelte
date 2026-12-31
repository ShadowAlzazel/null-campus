<script>
  import { onDestroy, onMount } from "svelte";
  import Floors from "./hotel/Floors.svelte";
  import Hall from "./hotel/Hall.svelte";
  import Lobby from "./hotel/Lobby.svelte";
  import { getState } from "./hotel/api.js";

  let loaded = $state(false);
  let error = $state("");
  let locked = $state(false);
  let keeperKey = $state("");
  let hotel = $state(null);

  // Where you stand: null is the lobby, "floors" is all floors, a floor id is that hallway, a room id is that room.
  let at = $state(new URLSearchParams(location.search).get("at"));

  let floors = $derived(hotel?.floors ?? []);
  let lobby = $derived(floors.find((item) => item.level === 1)?.lobby ?? null);
  let halls = $derived(floors.filter((item) => item.level > 1));
  let floorAt = $derived(halls.find((item) => item.id === at) ?? null);
  let roomAt = $derived(halls.flatMap((item) => item.rooms ?? []).find((item) => item.id === at) ?? null);
  let roomFloor = $derived(roomAt ? (halls.find((item) => item.id === roomAt.floor_id) ?? null) : null);
  let view = $derived(at === "floors" ? "floors" : floorAt ? "hall" : roomAt ? "room" : "lobby");

  function go(next) {
    at = next;
    error = "";
    const address = `${location.pathname}${next ? `?at=${encodeURIComponent(next)}` : ""}`;
    if (address !== `${location.pathname}${location.search}`) history.pushState({}, "", address);
    scrollTo({ top: 0 });
  }

  function returned() {
    at = new URLSearchParams(location.search).get("at");
  }

  async function load() {
    try {
      const data = await getState();
      hotel = { name: data.hotel, floors: data.floors ?? [], guests: data.guests ?? [] };
      error = "";
      locked = false;
    } catch (err) {
      error = err.message;
      locked = err.status === 401;
    } finally {
      loaded = true;
    }
  }

  function woke() {
    if (!document.hidden) load();
  }

  let timer;
  onMount(() => {
    load();
    timer = setInterval(woke, 2_000);
    addEventListener("popstate", returned);
    addEventListener("visibilitychange", woke);
  });
  onDestroy(() => {
    clearInterval(timer);
    removeEventListener("popstate", returned);
    removeEventListener("visibilitychange", woke);
  });
</script>

<main class="shell">
  {#if !loaded}
    <p class="quiet">Opening the window.</p>
  {:else if locked}
    <header class="mast">
      <div>
        <p class="eyebrow">Hotel</p>
        <h1 class="display">Keeper</h1>
        <p class="lede">The keeper key is printed when the hotel starts, and kept in its hotel.json.</p>
      </div>
    </header>
    <form
      class="row-form"
      onsubmit={(event) => {
        event.preventDefault();
        sessionStorage.setItem("nuly.keeper", keeperKey.trim());
        load();
      }}
    >
      <label>
        <span>Keeper key</span>
        <input bind:value={keeperKey} autocomplete="off" />
      </label>
      <button class="btn primary" type="submit" disabled={!keeperKey.trim()}>Unlock</button>
    </form>
  {:else if !hotel}
    <p class="error">{error || "The hotel is not answering."}</p>
  {:else}
    <nav class="crumbs" aria-label="Where you are">
      <button type="button" class:here={view === "lobby"} aria-current={view === "lobby" ? "page" : undefined} onclick={() => go(null)}>
        {lobby?.name ?? "Lobby"}
      </button>
      <button type="button" class:here={view === "floors"} aria-current={view === "floors" ? "page" : undefined} onclick={() => go("floors")}>
        All floors
      </button>
      {#if floorAt || roomFloor}
        {@const floor = floorAt || roomFloor}
        <button type="button" class:here={view === "hall"} aria-current={view === "hall" ? "page" : undefined} onclick={() => go(floor.id)}>
          {floor.name}
        </button>
      {/if}
      {#if roomAt}
        <span class="here" aria-current="page">{roomAt.name}</span>
      {/if}
    </nav>

    {#if view === "floors"}
      <Floors {floors} guests={hotel.guests} onOpen={go} onChanged={load} />
    {:else if view === "hall"}
      <Hall floor={floorAt} onOpenRoom={go} onChanged={load} onGone={() => go("floors")} />
    {:else if view === "room"}
      {#key roomAt.id}
        <Lobby
          colony={roomAt}
          floorName={roomFloor?.name ?? ""}
          onChanged={load}
          onGone={() => {
            go(roomFloor?.id ?? "floors");
            load();
          }}
        />
      {/key}
    {:else if lobby}
      <Lobby colony={lobby} isLobby hotelName={hotel.name} guests={hotel.guests} onOpenRoom={go} onChanged={load} />
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  {/if}
</main>
