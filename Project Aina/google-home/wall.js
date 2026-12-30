// Shows the party wall in Google Home, over Matter.
// It only talks to board.py on this same Pi, and to Google's hub on the home Wi-Fi.
import { Endpoint, Environment, ServerNode, VendorId } from "@matter/main";
import { BridgedDeviceBasicInformationServer } from "@matter/main/behaviors/bridged-device-basic-information";
import { DimmableLightDevice } from "@matter/main/devices/dimmable-light";
import { OnOffPlugInUnitDevice } from "@matter/main/devices/on-off-plug-in-unit";
import { AggregatorEndpoint } from "@matter/main/endpoints/aggregator";
import { QrCode } from "@matter/main/types";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";

const HOME = process.env.WALL_HOME || os.homedir();
const DATA = path.join(HOME, "google-home", "data");
const LIST = path.join(HOME, "google-home", "switches.json");
const CODE = path.join(HOME, "google-home", "code.txt");
const PORT = Number(process.env.WALL_PORT || 8080);
const EVERY = 5000;
const say = (...words) => console.log(...words);

// The wall
const pin = () => JSON.parse(fs.readFileSync(process.env.WALL_CONFIG || path.join(HOME, "config.json"), "utf8")).pin;
const wall = (where, body) => new Promise((done, fail) => {
    const text = body && JSON.stringify(body);
    const headers = { "X-Pin": pin(), ...(text && { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text) }) };
    const r = http.request({ host: "127.0.0.1", port: PORT, path: where, method: text ? "POST" : "GET", headers, timeout: 8000 }, a => {
        let got = "";
        a.on("data", d => (got += d)).on("error", fail).on("end", () => {
            if (a.statusCode !== 200) return fail(new Error(`the wall said ${a.statusCode}`));
            try { done(JSON.parse(got)); } catch (e) { fail(e); }
        });
    });
    r.on("timeout", () => r.destroy(new Error("the wall took too long"))).on("error", fail).end(text);
});

// Google counts brightness 1-254, the wall 10-100.
const toLevel = b => Math.max(1, Math.min(254, Math.round((b * 254) / 100)));
const toBright = l => Math.max(10, Math.min(100, Math.round((l * 100) / 254)));

Environment.default.vars.set("storage.path", DATA);
Environment.default.vars.set("log.level", process.env.WALL_LOG || "warn");
fs.mkdirSync(DATA, { recursive: true, mode: 0o700 });

const node = await ServerNode.create({
    id: "party-wall",
    network: { port: Number(process.env.WALL_MATTER_PORT || 5540) },
    commissioning: {},
    productDescription: { name: "Party wall", deviceType: AggregatorEndpoint.deviceType },
    basicInformation: {
        vendorName: "Home made", vendorId: VendorId(0xfff1), productName: "Party wall", productLabel: "Party wall", productId: 0x8000,
        nodeLabel: "Party wall", serialNumber: "party-wall-1", uniqueId: "party-wall",
        hardwareVersion: 1, hardwareVersionString: "1", softwareVersion: 1, softwareVersionString: "1",
    },
});
const bridge = new Endpoint(AggregatorEndpoint, { id: "bridge" });
await node.add(bridge);
const add = async (type, id, name, more) => {
    const e = new Endpoint(type.with(BridgedDeviceBasicInformationServer), {
        id, ...more,
        bridgedDeviceBasicInformation: { nodeLabel: name, productName: name, productLabel: name, serialNumber: `party-wall-${id}`, uniqueId: `wall-${id}`, reachable: true },
    });
    await bridge.add(e);
    return e;
};
const light = await add(DimmableLightDevice, "wall", "Party wall", { levelControl: { currentLevel: 200 } });
const switches = new Map();  // all others: categories, codes and named photos. id -> { e, name, known }
const everything = () => [light, ...[...switches.values()].map(x => x.e)];

// Google -> wall. `known` is what the wall last said, so its own news is never sent back to it.
const known = { power: undefined, level: undefined };
let busy = 0, touched = 0, reachable = true, misses = 0, line = Promise.resolve();
const send = body => {
    busy++;
    line = line.then(() => wall("/settings", body)).catch(e => say("could not reach the wall:", e.message)).finally(() => { busy--; touched = Date.now(); soon(300); });
};
light.events.onOff.onOff$Changed.on(on => {
    if (on === known.power) return;
    known.power = on;
    send({ power: on });
});
let settle;
light.events.levelControl.currentLevel$Changed.on(level => {
    if (level === known.level || level === null) return;
    known.level = level;
    if (!settle) busy++;  // sliding sends many levels: only the last one counts
    clearTimeout(settle);
    settle = setTimeout(() => { settle = undefined; busy--; send({ bright: toBright(known.level) }); }, 400);
});
// The switches. The wall says which there are and knows what they mean, so here they are all the same.
const addSwitch = async ([id, name]) => {
    const x = { name, known: undefined, e: await add(OnOffPlugInUnitDevice, id, name) };
    switches.set(id, x);
    x.e.events.onOff.onOff$Changed.on(on => {
        if (on === x.known) return;
        x.known = on;
        send({ switch: { id, on } });
    });
};
const sameSwitches = async list => {
    const names = new Map(list.map(([id, name]) => [id, name]));
    let changed = false;
    for (const [id, x] of switches) if (names.get(id) !== x.name) { switches.delete(id); await x.e.delete(); say("took away a switch"); changed = true; }
    for (const one of list) if (!switches.has(one[0])) { await addSwitch(one); say("added a switch"); changed = true; }
    if (changed) fs.writeFileSync(LIST, JSON.stringify(list.map(([id, name]) => [id, name])), { mode: 0o600 });
};
// Have all switches ready before Google looks. If the wall is still waking up, use those of last time, or Google would think that they are gone.
let first = [["bed", "Wall bedtime"]];
try { first = JSON.parse(fs.readFileSync(LIST, "utf8")); } catch {}
try { first = (await wall("/power")).switches || first; } catch {}
await sameSwitches(first);

// Wall -> Google
const reach = async ok => {
    if (ok === reachable) return;
    reachable = ok;
    say(ok ? "the wall is back" : "the wall is not answering");
    for (const e of everything()) await e.set({ bridgedDeviceBasicInformation: { reachable: ok } });
};
let timer;
const soon = ms => { clearTimeout(timer); timer = setTimeout(look, ms); };
async function look() {
    const asked = Date.now();
    try {
        const w = await wall("/power");
        misses = 0;
        await reach(true);
        if (!busy && touched < asked) {  // otherwise this is old news
            known.power = w.on;
            if (light.state.onOff.onOff !== w.on) await light.set({ onOff: { onOff: w.on } });
            if (toBright(light.state.levelControl.currentLevel ?? 1) !== w.bright) {
                known.level = toLevel(w.bright);
                await light.set({ levelControl: { currentLevel: known.level } });
            }
            if (w.switches) {  // an older board.py has none
                await sameSwitches(w.switches);
                for (const [id, , on] of w.switches) {
                    const x = switches.get(id);
                    x.known = on;
                    if (x.e.state.onOff.onOff !== on) await x.e.set({ onOff: { onOff: on } });
                }
            }
        }
    } catch (e) {
        if (++misses === 3) await reach(false).catch(() => {});
    }
    try { codes(); } catch {}  // between a removal and a fresh start there is no code
    soon(EVERY);
}

// The pairing code, for the setup script to show. Gone once Google has it.
let shown;
const codes = () => {
    const { commissioned, pairingCodes } = node.state.commissioning;
    const now = commissioned ? "" : pairingCodes.manualPairingCode;
    if (now === shown) return;
    shown = now;
    if (commissioned) return fs.rmSync(CODE, { force: true });
    fs.writeFileSync(CODE, `${QrCode.get(pairingCodes.qrPairingCode)}\nOr type this code: ${pairingCodes.manualPairingCode}\n`, { mode: 0o600 });
};
node.events.commissioning.commissioned.on(() => { say("joined Google Home"); shown = ""; fs.rmSync(CODE, { force: true }); });
node.events.commissioning.decommissioned.on(() => { say("removed from Google Home"); });

await node.start();
codes();
say(`ready after ${Math.round(process.uptime())} seconds, using ${Math.round(process.memoryUsage().rss / 1e6)} MB`);
soon(0);
for (const s of ["SIGTERM", "SIGINT"]) process.once(s, () => node.close().finally(() => process.exit(0)));
