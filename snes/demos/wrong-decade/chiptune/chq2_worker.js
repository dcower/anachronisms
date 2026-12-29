/**
 * ES Module Web Worker running CHQ2 polyphonic Transformer inference off the
 * main thread so the UI canvas and Web Audio clock never hitch.
 */

import { loadChq2Model, Chq2InfiniteSession } from "./chq2_engine.js";

let model = null;
let session = null;

self.onmessage = async (e) => {
  const { id, cmd, url, seedU16, tempIdx, opts } = e.data || {};
  try {
    if (cmd === "load") {
      model = await loadChq2Model(url || "./chiptune_chq2.bin");
      self.postMessage({
        id,
        ok: true,
        meta: {
          bytes: model.bytes,
          nParams: model.nParams,
          nLayers: model.nLayers,
          dModel: model.dModel,
          nHeads: model.nHeads,
          dFf: model.dFf,
          maxSeqLen: model.maxSeqLen,
          crc32: model.crc32,
        },
      });
    } else if (cmd === "init") {
      if (!model) throw new Error("CHQ2 model not loaded");
      session = new Chq2InfiniteSession(model, seedU16, tempIdx, opts || {});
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
