// Verify the canvas' two data paths without a browser:
//   flow.json -> graph  (applyFlow)
//   graph     -> flow.json (graphToFlow)
// If both hold, the only untested part left is pixels on a screen.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const here = __dirname;
const litegraphSrc = fs.readFileSync(path.join(here, "litegraph.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(here, "index.html"), "utf8");

// litegraph declares `LiteGraph` at top level, so it must run in a context
// object we keep a handle on (plain `eval` in a module leaves it local).
const sandbox = {
  console,
  Math,
  Date,
  JSON,
  Object,
  Array,
  String,
  Number,
  Boolean,
  Error,
  Float32Array,
  Uint8Array,
  Uint32Array,
  Int32Array,
  navigator: { userAgent: "node" },
  document: {
    createElement: () => ({ getContext: () => null, style: {} }),
    getElementById: () => ({ textContent: "", className: "", onclick: null, width: 800, height: 600 }),
    addEventListener: () => {},
  },
  setTimeout,
  clearTimeout,
};
sandbox.window = sandbox;
sandbox.global = sandbox;
vm.createContext(sandbox);
vm.runInContext(litegraphSrc, sandbox);
const LiteGraph = sandbox.LiteGraph;
if (!LiteGraph) throw new Error("LiteGraph did not load");

// Pull the pure functions out of index.html so the test uses the REAL code,
// not a copy that can drift from what ships.
function extract(name, endMarker) {
  const start = htmlSrc.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`missing ${name}`);
  const end = htmlSrc.indexOf(endMarker, start);
  return htmlSrc.slice(start, end);
}

const applyFlowSrc = extract("applyFlow", "function graphToFlow");
const graphToFlowSrc = extract("graphToFlow", "// -- wiring");

// Minimal stubs for the two globals those functions touch.
const canvasStub = { setGraph(g) { this.graph = g; } };
sandbox.canvas = canvasStub;

const NODE_KINDS = ["tag", "summarize", "cooldown", "reflect", "structure",
  "decay", "dedupe", "contradiction", "perception"];
const MODEL_CHOICES = ["", "summarizer", "reflector", "tagger", "auto"];
const KIND_INFO = { tag: {}, summarize: {}, cooldown: {}, reflect: {}, structure: {} };
sandbox.NODE_KINDS = NODE_KINDS;
sandbox.MODEL_CHOICES = MODEL_CHOICES;
sandbox.KIND_INFO = KIND_INFO;

function FlowNode() {
  this.addOutput("after", "flow");
  this.addInput("next", "flow");
  this.properties = {};
  this.size = [220, 96];
}
FlowNode.prototype.onNodeCreated = function () {};
FlowNode.prototype.onKindChanged = function () {};
FlowNode.prototype.onDrawForeground = function () {};
LiteGraph.registerNodeType("engram/flow", FlowNode);

// The extracted functions reference `LGraph`, `canvas` and the kind tables,
// all of which live in the sandbox; run them there too so the real script
// semantics are what gets exercised.
sandbox.__applyFlowSrc = applyFlowSrc;
sandbox.__graphToFlowSrc = graphToFlowSrc;
const api = vm.runInContext(
  `(function () {
     ${applyFlowSrc}
     ${graphToFlowSrc}
     return { applyFlow: applyFlow, graphToFlow: graphToFlow };
   })()`,
  sandbox
);

const original = JSON.parse(fs.readFileSync(path.join(here, "flow.json"), "utf8"));
// The page keeps the loaded document in `flowData`; mirror that here.
sandbox.flowData = original;
const graph = api.applyFlow(original);

let failures = 0;
function check(label, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? " :: " + detail : ""}`);
  if (!ok) failures += 1;
}

check("graph has every node", graph._nodes.length === original.nodes.length,
  `${graph._nodes.length}/${original.nodes.length}`);

const kinds = graph._nodes.map((n) => n.properties.kind).sort().join(",");
const wantKinds = original.nodes.map((n) => n.kind).sort().join(",");
check("kinds preserved", kinds === wantKinds, kinds);

const edgeCount = Object.keys(graph.links || {}).length;
check("edges rebuilt from `after`", edgeCount === original.nodes.length - 1,
  `${edgeCount} links`);

// Round-trip: the JSON the canvas would save must still describe the same flow.
const round = api.graphToFlow(graph);
check("round-trip node count", round.nodes.length === original.nodes.length);
check("round-trip version", round.version === original.version);
check("round-trip keeps auto off", round.modes.auto.enabled === false);

const afterOf = (flow, id) => (flow.nodes.find((n) => n.id === id) || {}).after || [];
check("round-trip keeps tag -> summarize",
  afterOf(round, "summarize").includes("tag"),
  JSON.stringify(afterOf(round, "summarize")));
check("tag node has no upstream",
  afterOf(round, "tag").length === 0,
  JSON.stringify(afterOf(round, "tag")));
check("structure still follows reflect",
  afterOf(round, "structure").includes("reflect"));

// A node the user drags in has no id yet; saving must mint one rather than
// emit `undefined`, which would make `engram flow validate` reject the file.
const fresh = LiteGraph.createNode("engram/flow");
fresh.properties.kind = "decay";
fresh.pos = [10, 10];
graph.add(fresh);
const saved = api.graphToFlow(graph);
const ids = saved.nodes.map((n) => n.id);
check("new node gets an id", ids.every(Boolean), JSON.stringify(ids));
check("ids are unique", new Set(ids).size === ids.length);

console.log(failures === 0 ? "\nALL CHECKS PASSED" : `\n${failures} CHECK(S) FAILED`);
process.exit(failures === 0 ? 0 : 1);
