/**
 * ES Module Web Worker running CHQ2 polyphonic Transformer inference off the
 * main thread so the UI canvas and Web Audio clock never hitch.
 * Caches multiple CHQ2 model sizes by key (chq2-s, chq2-m, chq2-l).
 */

import { loadChq2Model, Chq2InfiniteSession } from "./chq2_engine.js";

const models = new Map();
let session = null;

self.onmessage = async (e) => {
  const { id, cmd, key, url, seedU16, tempIdx, opts } = e.data || {};
  try {
    if (cmd === "load") {
      const mKey = key || "chq2-m";
      const mUrl = url || "./chiptune_chq2_m.bin";
      if (!models.has(mKey)) {
        const loaded = await loadChq2Model(mUrl);
        models.set(mKey, loaded);
      }
      const m = models.get(mKey);
      self.postMessage({
        id,
        ok: true,
        key: mKey,
        meta: {
          bytes: m.bytes,
          nParams: m.nParams,
          nLayers: m.nLayers,
          dModel: m.dModel,
          nHeads: m.nHeads,
          dFf: m.dFf,
          maxSeqLen: m.maxSeqLen,
          crc32: m.crc32,
        },
      });
    } else if (cmd === "init") {
      const mKey = key || "chq2-m";
      const m = models.get(mKey);
      if (!m) throw new Error(`CHQ2 model not loaded: ${mKey}`);
      session = new Chq2InfiniteSession(m, seedU16, tempIdx, opts || {});
      self.postMessage({ id, ok: true });
    } else if (cmd === "setTemp") {
      if (session) session.setTemp(tempIdx);
      self.postMessage({ id, ok: true });
    } else if (cmd === "next") {
      if (!session) throw new Error("CHQ2 session not initialized");
      const phrase = session.generateNextPhrase();
      self.postMessage({ id, ok: true, phrase, totalTokens: session.totalTokens });
    } else {
      throw new Error(`Unknown worker command: ${cmd}`);
    }
  } catch (err) {
    self.postMessage({ id, ok: false, error: err && err.message ? err.message : String(err) });
  }
};
