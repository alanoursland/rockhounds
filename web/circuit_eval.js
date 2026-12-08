/**
 * Browser & Node.js evaluator for modenexus compiled finite-domain d-DNNF circuits
 * (format: "modenexus.compiled_system.v1").
 *
 * Uses Darwiche's 2-pass log-space differential sweep (one bottom-up evaluation
 * pass + one top-down derivative pass) to compute exact unnormalized posterior
 * masses for all taxa simultaneously in O(|E|) time.
 *
 * Zero external dependencies. Works as both a browser global (window.RockhoundsEngine)
 * and a CommonJS module (module.exports) for Node.js parity testing.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.RockhoundsEngine = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const CONFIDENCE = Object.freeze({
    certain: 1.0,
    sure: 0.95,
    probably: 0.8,
    guessing: 0.55,
  });

  const KIND_FALSE = 0;
  const KIND_TRUE = 1;
  const KIND_LIT = 2;
  const KIND_AND = 3;
  const KIND_OR = 4;

  function logAdd(a, b) {
    if (a === -Infinity) return b;
    if (b === -Infinity) return a;
    if (a >= b) return a + Math.log1p(Math.exp(b - a));
    return b + Math.log1p(Math.exp(a - b));
  }

  function logSumExp(arr, len) {
    let maxVal = -Infinity;
    for (let i = 0; i < len; i++) {
      if (arr[i] > maxVal) maxVal = arr[i];
    }
    if (maxVal === -Infinity) return -Infinity;
    let sum = 0.0;
    for (let i = 0; i < len; i++) {
      if (arr[i] !== -Infinity) {
        sum += Math.exp(arr[i] - maxVal);
      }
    }
    return maxVal + Math.log(sum);
  }

  class CompiledCircuit {
    constructor(circuitJson) {
      if (circuitJson.format !== "modenexus.compiled_system.v1") {
        throw new Error("Unsupported circuit format: " + circuitJson.format);
      }
      this.numNodes = circuitJson.header.num_nodes;
      this.numWeightSlots = circuitJson.header.num_weight_slots;
      this.root = circuitJson.root;
      this.kinds = Int8Array.from(circuitJson.kinds);
      this.lits = Int32Array.from(circuitJson.lits);
      this.children = circuitJson.children;
      this.specSizes = Int32Array.from(circuitJson.spec_sizes);

      // Prefix sums give the starting weight slot for each fd_var
      this.offsets = new Int32Array(this.specSizes.length);
      let acc = 0;
      for (let v = 0; v < this.specSizes.length; v++) {
        this.offsets[v] = acc;
        acc += this.specSizes[v];
      }

      // Base log weights
      this.baseLogWeights = new Float64Array(this.numWeightSlots);
      for (let s = 0; s < this.numWeightSlots; s++) {
        const w = circuitJson.weights[s];
        this.baseLogWeights[s] = w > 0.0 ? Math.log(w) : -Infinity;
      }

      // Variable metadata lookup
      this.varsByName = Object.create(null);
      for (const v of circuitJson.vars) {
        const valToIdx = Object.create(null);
        if (v.values) {
          for (let i = 0; i < v.values.length; i++) {
            valToIdx[v.values[i]] = i;
          }
        }
        this.varsByName[v.name] = {
          name: v.name,
          fdVar: v.fd_var,
          values: v.values,
          valToIdx: valToIdx,
          boundaries: v.boundaries,
          offset: this.offsets[v.fd_var],
          size: this.specSizes[v.fd_var],
        };
      }

      this.rockVar = this.varsByName["rock"];
      this.numRocks = this.rockVar.size;
      this.rockOffset = this.rockVar.offset;

      // Scratch buffers reused across sweeps to avoid GC churn
      this._vals = new Float64Array(this.numNodes);
      this._deriv = new Float64Array(this.numNodes);
      this._orBuf = new Float64Array(circuitJson.header.max_children || 64);
      this._rockGrad = new Float64Array(this.numRocks);
      this._lwBuf = new Float64Array(this.numWeightSlots);
    }

    valueIndex(varMeta, val) {
      if (varMeta.boundaries != null) {
        const x = Number(val);
        const b = varMeta.boundaries;
        const n = b.length - 1;
        for (let k = 0; k < n; k++) {
          if (x >= b[k] && x < b[k + 1]) return k;
        }
        if (x === b[n]) return n - 1;
        throw new Error("Value " + x + " out of bounds for " + varMeta.name);
      }
      const idx = varMeta.valToIdx[val];
      if (idx === undefined) {
        throw new Error("Unknown value " + JSON.stringify(val) + " for " + varMeta.name);
      }
      return idx;
    }

    buildLogWeights(hard, soft) {
      const lw = this._lwBuf;
      lw.set(this.baseLogWeights);

      if (hard) {
        for (const name of Object.keys(hard)) {
          const vm = this.varsByName[name];
          if (!vm) continue;
          const k = this.valueIndex(vm, hard[name]);
          const off = vm.offset;
          const sz = vm.size;
          for (let j = 0; j < sz; j++) {
            if (j !== k) lw[off + j] = -Infinity;
          }
        }
      }

      if (soft) {
        for (const name of Object.keys(soft)) {
          const vm = this.varsByName[name];
          if (!vm) continue;
          const row = soft[name];
          const off = vm.offset;
          const sz = vm.size;
          for (let j = 0; j < sz; j++) {
            const valKey = vm.values[j];
            const p = row[valKey];
            lw[off + j] = p > 0.0 ? Math.log(p) : -Infinity;
          }
        }
      }

      return lw;
    }

    /**
     * Exact unnormalized mass P(rock = r, evidence) for every rock r,
     * computed in two linear sweeps over the circuit.
     * Returns an object mapping rockName -> mass (omitting zero-mass rocks).
     */
    rockMasses(hard, soft) {
      const lw = this.buildLogWeights(hard, soft);
      const vals = this._vals;
      const deriv = this._deriv;
      const orBuf = this._orBuf;
      const kinds = this.kinds;
      const lits = this.lits;
      const children = this.children;
      const n = this.numNodes;

      // 1. Bottom-up forward pass (log-space)
      for (let i = 0; i < n; i++) {
        const k = kinds[i];
        if (k === KIND_LIT) {
          vals[i] = lw[lits[i]];
        } else if (k === KIND_AND) {
          const ch = children[i];
          let sum = 0.0;
          for (let j = 0; j < ch.length; j++) {
            const cv = vals[ch[j]];
            if (cv === -Infinity) {
              sum = -Infinity;
              break;
            }
            sum += cv;
          }
          vals[i] = sum;
        } else if (k === KIND_OR) {
          const ch = children[i];
          const len = ch.length;
          for (let j = 0; j < len; j++) {
            orBuf[j] = vals[ch[j]];
          }
          vals[i] = logSumExp(orBuf, len);
        } else if (k === KIND_TRUE) {
          vals[i] = 0.0;
        } else {
          vals[i] = -Infinity;
        }
      }

      if (vals[this.root] === -Infinity) {
        return Object.create(null);
      }

      // 2. Top-down differential pass (log ∂Z / ∂f_i)
      deriv.fill(-Infinity);
      deriv[this.root] = 0.0;

      for (let i = n - 1; i >= 0; i--) {
        const di = deriv[i];
        if (di === -Infinity) continue;
        const k = kinds[i];
        if (k === KIND_OR) {
          const ch = children[i];
          for (let j = 0; j < ch.length; j++) {
            const c = ch[j];
            deriv[c] = logAdd(deriv[c], di);
          }
        } else if (k === KIND_AND) {
          const ch = children[i];
          let zeroCount = 0;
          let zeroIdx = -1;
          for (let j = 0; j < ch.length; j++) {
            if (vals[ch[j]] === -Infinity) {
              zeroCount++;
              zeroIdx = j;
              if (zeroCount > 1) break;
            }
          }
          if (zeroCount === 0) {
            const vi = vals[i];
            for (let j = 0; j < ch.length; j++) {
              const c = ch[j];
              deriv[c] = logAdd(deriv[c], di + (vi - vals[c]));
            }
          } else if (zeroCount === 1) {
            let prodOthers = 0.0;
            for (let j = 0; j < ch.length; j++) {
              if (j !== zeroIdx) prodOthers += vals[ch[j]];
            }
            const c = ch[zeroIdx];
            deriv[c] = logAdd(deriv[c], di + prodOthers);
          }
        }
      }

      // 3. Collect log derivatives for rock literal slots
      const rockGrad = this._rockGrad;
      rockGrad.fill(-Infinity);
      const rOff = this.rockOffset;
      const rEnd = rOff + this.numRocks;

      for (let i = 0; i < n; i++) {
        if (kinds[i] === KIND_LIT) {
          const slot = lits[i];
          if (slot >= rOff && slot < rEnd) {
            const rIdx = slot - rOff;
            rockGrad[rIdx] = logAdd(rockGrad[rIdx], deriv[i]);
          }
        }
      }

      const out = Object.create(null);
      const rockNames = this.rockVar.values;
      for (let r = 0; r < this.numRocks; r++) {
        const logW = lw[rOff + r];
        const logG = rockGrad[r];
        if (logW !== -Infinity && logG !== -Infinity) {
          const m = Math.exp(logW + logG);
          if (m > 0.0) {
            out[rockNames[r]] = m;
          }
        }
      }
      return out;
    }
  }

  function sumArray(arr) {
    let total = 0.0;
    for (let i = 0; i < arr.length; i++) total += arr[i];
    return total;
  }

  function entropy(masses) {
    const total = sumArray(masses);
    if (total <= 0.0) return 0.0;
    let h = 0.0;
    for (let i = 0; i < masses.length; i++) {
      const p = masses[i] / total;
      if (p > 0.0) h -= p * Math.log(p);
    }
    return h;
  }

  class Session {
    constructor(circuit, ui, answers) {
      this.circuit = circuit instanceof CompiledCircuit ? circuit : new CompiledCircuit(circuit);
      this.ui = ui;
      this.questions = ui.questions;
      this.questionOrder = Object.keys(ui.questions);
      this.taxa = ui.taxa.slice();
      this.answers = answers ? answers.slice() : [];
    }

    fork(answers) {
      return new Session(this.circuit, this.ui, answers);
    }

    answered() {
      return this.answers.map((a) => a.question);
    }

    remaining() {
      const done = new Set(this.answered());
      return this.questionOrder.filter((n) => !done.has(n));
    }

    answer(question, label, confidence) {
      const conf = confidence || "sure";
      const q = this.questions[question];
      if (!q) throw new Error("Unknown question: " + question);
      const opt = q.options.find((o) => o.label === label);
      if (!opt) throw new Error("Unknown option " + JSON.stringify(label) + " for " + question);
      // Replace any existing answer for this question to support live editing
      const idx = this.answers.findIndex((a) => a.question === question);
      const entry = { question, label, value: opt.value, confidence: conf };
      if (idx >= 0) {
        this.answers[idx] = entry;
      } else {
        this.answers.push(entry);
      }
    }

    skip(question) {
      const idx = this.answers.findIndex((a) => a.question === question);
      const entry = { question, label: "(skipped)", value: null, confidence: "guessing" };
      if (idx >= 0) {
        this.answers[idx] = entry;
      } else {
        this.answers.push(entry);
      }
    }

    removeAnswer(question) {
      this.answers = this.answers.filter((a) => a.question !== question);
    }

    reset() {
      this.answers = [];
    }

    _split(skipQuestion) {
      const hard = Object.create(null);
      const soft = Object.create(null);
      for (const a of this.answers) {
        if (a.question === skipQuestion || a.value === null || a.value === undefined) {
          continue;
        }
        const q = this.questions[a.question];
        const keep = CONFIDENCE[a.confidence];
        if (keep >= 1.0 || q.kind === "quantized") {
          hard[a.question] = a.value;
          continue;
        }
        const others = q.options.filter((o) => o.value !== a.value).map((o) => o.value);
        const row = Object.create(null);
        row[a.value] = keep;
        if (others.length > 0) {
          const spill = (1.0 - keep) / others.length;
          for (const v of others) {
            row[v] = spill;
          }
        }
        soft[a.question] = row;
      }
      return { hard, soft };
    }

    _mass(extra) {
      const { hard, soft } = this._split();
      if (extra) {
        hard[extra[0]] = extra[1];
        delete soft[extra[0]];
      }
      return this.circuit.rockMasses(hard, soft);
    }

    posterior() {
      const mass = this._mass();
      const names = Object.keys(mass);
      if (names.length === 0) return [];
      let total = 0.0;
      for (let i = 0; i < names.length; i++) total += mass[names[i]];
      if (total <= 0.0) return [];
      const out = names.map((name) => ({ name, posterior: mass[name] / total }));
      out.sort((a, b) => b.posterior - a.posterior || (a.name < b.name ? -1 : 1));
      return out;
    }

    strictSurvivors() {
      const hard = Object.create(null);
      for (const a of this.answers) {
        if (a.value !== null && a.value !== undefined) {
          hard[a.question] = a.value;
        }
      }
      const mass = this.circuit.rockMasses(hard, null);
      return Object.keys(mass).sort((a, b) => mass[b] - mass[a]);
    }

    contradicted() {
      return this.strictSurvivors().length === 0;
    }

    valueOfInformation() {
      const base = this._mass();
      const baseVals = Object.values(base);
      if (baseVals.length === 0) return [];
      const h0 = entropy(baseVals);

      const out = [];
      for (const name of this.remaining()) {
        const q = this.questions[name];
        const branches = [];
        for (const opt of q.options) {
          const m = this._mass([name, opt.value]);
          const vals = Object.values(m);
          if (vals.length > 0) branches.push(vals);
        }
        let total = 0.0;
        const branchSums = [];
        for (let i = 0; i < branches.length; i++) {
          const s = sumArray(branches[i]);
          branchSums.push(s);
          total += s;
        }
        if (total <= 0.0) continue;
        let expected = 0.0;
        for (let i = 0; i < branches.length; i++) {
          expected += (branchSums[i] / total) * entropy(branches[i]);
        }
        const voi = h0 - expected;
        out.push({ question: name, voi, voiPerCost: voi / q.cost });
      }
      out.sort((a, b) => b.voiPerCost - a.voiPerCost);
      return out;
    }

    nextQuestion(minGain) {
      const threshold = minGain === undefined ? 1e-4 : minGain;
      const ranked = this.valueOfInformation();
      if (ranked.length === 0) return null;
      if (ranked[0].voi < threshold) return null;
      return { name: ranked[0].question, ...this.questions[ranked[0].question] };
    }

    discriminators(top, runnerUp) {
      const out = [];
      for (const name of this.remaining()) {
        const q = this.questions[name];
        let best = 0.0;
        for (const opt of q.options) {
          const m = this._mass([name, opt.value]);
          const vals = Object.values(m);
          if (vals.length === 0) continue;
          const total = sumArray(vals);
          if (total <= 0.0) continue;
          const gap = Math.abs((m[top] || 0.0) - (m[runnerUp] || 0.0)) / total;
          if (gap > best) best = gap;
        }
        if (best > 0.0) {
          out.push({ question: name, gap: best });
        }
      }
      out.sort((a, b) => b.gap - a.gap);
      return out;
    }

    counterfactuals() {
      const current = this.posterior();
      if (current.length === 0) return [];
      const top = current[0].name;

      const out = [];
      for (let i = 0; i < this.answers.length; i++) {
        const a = this.answers[i];
        if (a.value === null || a.value === undefined) continue;
        const q = this.questions[a.question];
        const keep = this.answers.filter((_, idx) => idx !== i);
        for (const opt of q.options) {
          if (opt.value === a.value) continue;
          const probe = this.fork(
            keep.concat([{ question: a.question, label: opt.label, value: opt.value, confidence: a.confidence }])
          );
          const alt = probe.posterior();
          if (alt.length > 0 && alt[0].name !== top) {
            out.push({ question: a.question, alternative: opt.label, becomes: alt[0].name });
            break;
          }
        }
      }
      return out;
    }
  }

  return {
    CONFIDENCE,
    CompiledCircuit,
    Session,
  };
});
