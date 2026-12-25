import { mount } from "svelte";
import App from "./App.svelte";
// Fonts are bundled, not fetched from a font service: a visitor's browser talks only to this site.
import "@fontsource/cinzel/500.css";
import "@fontsource/cinzel/600.css";
import "@fontsource/eb-garamond/400.css";
import "@fontsource/eb-garamond/400-italic.css";
import "@fontsource/eb-garamond/500.css";
import "@fontsource/eb-garamond/600.css";
import "./app.css";

const target = document.getElementById("app");
target.replaceChildren();
mount(App, { target });
