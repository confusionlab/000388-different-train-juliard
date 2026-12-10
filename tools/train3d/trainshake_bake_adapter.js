// Adapter for the procedural engine's bake (tools/train3d/procplay_bake.mjs --post tools/train3d/trainshake_bake_adapter.js):
// evaluated in the page before the bake. The train-motion post-layer (q3d.trainshake, src/train/trainshake_layer.js) is run
// by the bake anyway (after pp.update(t), every frame); this only sets it up for Unreal: the Unreal train speed
// (tools/unreal/dt_config.json train_speed_mps = 22 m/s, the web default) and a track that repeats over the 1700-frame segment at that speed,
// so the players' response matches the car-body bake (tools/train3d/trainshake_bake.mjs) frame for frame.
// To bake with a saved parameter object as well, set window.__trainshakeParams before (or edit the object below).
(() => {
  const ts = window.__train && window.__train.q3d && window.__train.q3d.trainshake;
  if (!ts) throw new Error('trainshake layer missing (q3d.trainshake)');
  ts.setBake(Object.assign({}, window.__trainshakeParams || {}, { bakeSpeed: 22, loopSpeed: 22, loopSeconds: 1700 * 1001 / 30000, enabled: true }));
})();
