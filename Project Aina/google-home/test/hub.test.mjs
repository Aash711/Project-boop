// Test only: a stand-in for Google's hub. Run it with ./run.sh
import { Endpoint, Environment, ServerNode } from "@matter/main";
import { ManualPairingCodeCodec } from "@matter/main/types";
import { ControllerBehavior } from "@matter/main/node";
import fs from "node:fs";
// When a switch appears, this stand-in can ask about it before it has finished setting it up, and then it gives up on everything.
// "Not known yet" is the right answer, so give that instead. This is about the pretend hub only, not about the add-on.
for (const ask of ["maybeStateOf", "maybeFeaturesOf"]) {
    const real = Endpoint.prototype[ask];
    Endpoint.prototype[ask] = function (...a) {
        try { return real.apply(this, a); } catch (e) { if (e?.constructor?.name === "UninitializedDependencyError") return undefined; throw e; }
    };
}
const [code, data] = process.argv.slice(2);
Environment.default.vars.set("storage.path", data); Environment.default.vars.set("log.level", process.env.HUB_LOG || "error");
const hub = await ServerNode.create(ServerNode.RootEndpoint.with(ControllerBehavior), { id: "hub", network: { port: 5550 }, commissioning: { enabled: false }, controller: { adminFabricLabel: "test hub" } });
await hub.start();
const wait = ms => new Promise(r => setTimeout(r, ms));
const t0 = Date.now(), took = () => ((Date.now() - t0) / 1000).toFixed(1) + "s";
let peer = [...hub.peers][0];
if (!peer) { const c = ManualPairingCodeCodec.decode(code); peer = await hub.peers.commission({ passcode: c.passcode, shortDiscriminator: c.shortDiscriminator, timeout: 90000 }); console.log("paired in", took()); }
else await peer.start?.();
await wait(2500);
const all = []; const walk = e => { for (const p of e.parts) { all.push(p); walk(p); } }; walk(peer);
const by = {};
for (const e of all) { let n; try { n = e.stateOf("bridgedDeviceBasicInformation").nodeLabel; } catch {} if (n) by[n] = e; }
const dev = Object.fromEntries(Object.entries(by));
// Switches can come and go while the wall runs, so look again.
const again = () => { all.length = 0; walk(peer); for (const n in dev) delete dev[n]; for (const e of all) { let n; try { n = e.stateOf("bridgedDeviceBasicInformation").nodeLabel; } catch {} if (n) dev[n] = e; } };
const wall = async () => (await fetch("http://127.0.0.1:8099/power", { headers: { "X-Pin": "4321" } })).json();
const post = b => fetch("http://127.0.0.1:8099/settings", { method: "POST", headers: { "X-Pin": "4321", "Content-Type": "application/json" }, body: JSON.stringify(b) });
const seen = () => Object.fromEntries(Object.entries(dev).map(([n, e]) => [n, [e.stateOf("onOff").onOff, e.maybeStateOf?.("levelControl")?.currentLevel, e.stateOf("bridgedDeviceBasicInformation").reachable].filter(x => x !== undefined).join("/")]));
console.log("devices", Object.keys(dev).join(", ")); console.log("hub sees", JSON.stringify(seen()));
if (process.argv[4] === "again") {  // after a restart: just watch, and press one button
    await dev["Party wall"].commandsOf("onOff").on();
    let was; const end = Date.now() + 34000;
    while (Date.now() < end) { const now = JSON.stringify(seen()); if (now !== was) console.log(took(), was = now); await wait(200); }
    await hub.close(); process.exit(0);
}
const on = n => dev[n].stateOf("onOff").onOff;
let bad = 0;
const until = async (name, f, ms = 15000) => { const t = Date.now(); for (;;) { const ok = await f(); if (ok) { console.log("ok  ", name, ((Date.now() - t) / 1000).toFixed(1) + "s"); return; } if (Date.now() - t > ms) { bad++; console.log("FAIL", name, JSON.stringify([await wall(), seen()])); return; } await wait(100); } };
const cmd = (n, c, m, a) => dev[n].commandsOf(c)[m](a);
const list = async (...voice) => { await post({ voice }); };
await until("the first switches are there", () => { again(); return Object.keys(dev).length === 6; });
await list("bed", "mix-fun", "mix-sports", "mix-travel", "house", "scan", "wifi", "host", "next");
await until("ticked switches arrive", () => { again(); return dev["Wall host code"] && dev["Wall next scene"] && !dev["Wall guests"]; });
await cmd("Wall sports", "onOff", "on"); await until("sports on", async () => (await wall()).mode === "mix-sports"); await until("nothing on: back to the usual mix", async () => (await wall()).mode === "auto", 60000); await until("hub sees sports off", () => !on("Wall sports"));
const L = "Party wall", H = "Wall living house", G = "Wall guest code", B = "Wall bedtime";

await cmd(L, "onOff", "off"); await until("off reaches the wall", async () => !(await wall()).on);
await cmd(L, "onOff", "on"); await until("on reaches the wall", async () => (await wall()).on);
await cmd(L, "levelControl", "moveToLevelWithOnOff", { level: 76, transitionTime: 0, optionsMask: {}, optionsOverride: {} }); await until("30% brightness", async () => (await wall()).bright === 30);
await cmd(H, "onOff", "on"); await until("living house on", async () => (await wall()).mode === "house"); await until("hub sees it on", () => on(H));
await cmd(G, "onOff", "on"); await until("guest code on", async () => (await wall()).mode === "scan"); await until("living house shows off by itself", () => !on(H));
await cmd("Wall host code", "onOff", "on"); await until("host code on, guest still chosen", async () => { const w = await wall(); return w.host && w.mode === "scan"; }); await cmd("Wall host code", "onOff", "off"); await until("host code off", async () => !(await wall()).host);
await cmd("Wall Wi-Fi code", "onOff", "on"); await until("wifi code on", async () => (await wall()).wifi); await cmd("Wall Wi-Fi code", "onOff", "off"); await until("wifi code off", async () => !(await wall()).wifi);
await Promise.all([cmd(L, "onOff", "off"), cmd(G, "onOff", "off")]); await wait(1500); await until("everything off stays off", async () => { const w = await wall(); return !w.on && w.mode === "auto"; });
await cmd(H, "onOff", "on"); await until("a scene wakes the wall", async () => (await wall()).on); await until("light shows on", () => on(L));
await cmd(B, "onOff", "on"); await until("bedtime", async () => (await wall()).bed); await cmd(B, "onOff", "off"); await until("bedtime undone", async () => !(await wall()).bed);
await post({ bright: 60, mode: "auto" }); await until("wall page brightness reaches the hub", () => Math.abs(dev[L].stateOf("levelControl").currentLevel - 152) < 2);
await post({ power: false }); await until("wall page off reaches the hub", () => !on(L)); await post({ power: true }); await until("wall page on reaches the hub", () => on(L));
// categories, a button and named photos
await cmd("Wall travel", "onOff", "on"); await until("travel on", async () => (await wall()).mode === "mix-travel"); await until("hub sees travel on", () => on("Wall travel"));
await cmd("Wall next scene", "onOff", "on"); await until("next scene springs back", () => !on("Wall next scene"));
await cmd("Wall travel", "onOff", "off"); await until("travel off", async () => (await wall()).mode === "auto");
const photo = fs.readdirSync(process.env.WALL_PHOTOS).sort(), name = (n, label) => fetch("http://127.0.0.1:8099/called", { method: "POST", headers: { "X-Pin": "4321", "Content-Type": "application/json" }, body: JSON.stringify({ name: n, label }) });
const lit = async label => (await wall()).switches.find(x => x[1] === label)?.[2];
await name(photo[0], "Mia and Leo"); await name(photo[1], "The beach");
await until("named photos arrive by themselves", () => { again(); return dev["Mia and Leo"] && dev["The beach"]; });
await cmd("Mia and Leo", "onOff", "on"); await until("photo on", () => lit("Mia and Leo")); await until("hub sees the photo on", () => on("Mia and Leo"));
await cmd("The beach", "onOff", "on"); await until("the other photo takes over", async () => await lit("The beach") && !await lit("Mia and Leo")); await until("hub sees the first one off", () => !on("Mia and Leo"));
await cmd("The beach", "onOff", "off"); await until("photo off", async () => !await lit("The beach"));
await name(photo[1], ""); await until("a photo without a name goes away", () => { again(); return dev["Mia and Leo"] && !dev["The beach"]; });
await wait(6000); const w = await wall(); console.log(w.bright === 60 && w.on ? "ok   nothing drifts" : "FAIL drift " + JSON.stringify(w));
console.log(bad ? `${bad} FAILED` : "all passed", took());
if (process.argv[4] === "leave") { await peer.decommission(); console.log("left"); }
await hub.close(); process.exit(bad ? 1 : 0);
