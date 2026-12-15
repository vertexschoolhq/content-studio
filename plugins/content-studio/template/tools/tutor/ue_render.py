"""Clean vertical shots from Unreal with no UI and no mouse: Level Sequence + Movie Render Queue (UE 5.9).

    import ue_mcp, ue_render
    m = ue_mcp.UnrealMCP(timeout=180); m.connect()
    ue_render.render_shot(m, "drift", out_dir, frames=90,
                          keys=[{"f": 0, "x": 90, "y": 140, "z": 150, "pitch": 0, "yaw": 25},
                                {"f": 90, "x": 130, "y": 150, "z": 150, "pitch": 0, "yaw": 25}])

The project needs the MovieRenderPipeline plugin. Each shot: a CineCameraActor (label GR_ShotCam) with a 9:16
filmback, a sequence in SEQ_DIR with linear transform keys and a camera cut, one MRQ job rendered in PIE to a PNG
sequence, then ffmpeg makes <name>.mp4. A one-frame shot is a still (<name>.png). Warm-up frames let Lumen and the
volumetric fog settle before frame 0.
"""
import glob
import json
import os
import shutil
import subprocess
import time

PY = "editor_toolset.toolsets.python_scripting.PythonScriptingTools"
SEQ_DIR = "/Game/Tutorials/GodRays/Seq"
SENSOR_W = 13.365  # mm; 9:16 filmback so the frame is exactly the output shape
SHARP = {"r.VolumetricFog.GridPixelSize": 8, "r.VolumetricFog.GridSizeZ": 128}
SOFT = {"r.VolumetricFog.GridPixelSize": 16, "r.VolumetricFog.GridSizeZ": 64}
CUT_SAMPLES = {"r.VolumetricFog.HistoryMissSupersampleCount": 16}  # less fog noise right after a cut

_BUILD = r'''
import json
P = json.loads(%r)
eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
cam = next((a for a in eas.get_all_level_actors() if a.get_actor_label() == "GR_ShotCam"), None)
if cam is None:
    cam = eas.spawn_actor_from_class(unreal.CineCameraActor, unreal.Vector(0, 0, 0))
    cam.set_actor_label("GR_ShotCam")
cc = cam.get_cine_camera_component()
fb = cc.get_editor_property("filmback")
fb.sensor_width, fb.sensor_height = P["sensor_w"], P["sensor_h"]
cc.set_editor_property("filmback", fb)
cc.set_editor_property("current_focal_length", P["focal"])
fs = cc.get_editor_property("focus_settings")
fs.focus_method = unreal.CameraFocusMethod.DISABLE
cc.set_editor_property("focus_settings", fs)
k0 = P["keys"][0]
cam.set_actor_location_and_rotation(unreal.Vector(k0["x"], k0["y"], k0["z"]),
                                    unreal.Rotator(roll=k0.get("roll", 0), pitch=k0["pitch"], yaw=k0["yaw"]), False, False)

full = P["seq_dir"] + "/" + P["name"]
if unreal.EditorAssetLibrary.does_asset_exist(full):
    unreal.EditorAssetLibrary.delete_asset(full)
seq = unreal.AssetToolsHelpers.get_asset_tools().create_asset(P["name"], P["seq_dir"], unreal.LevelSequence,
                                                              unreal.LevelSequenceFactoryNew())
seq.set_display_rate(unreal.FrameRate(P["fps"], 1))
seq.set_playback_start(0)
seq.set_playback_end(P["frames"])
b = seq.add_possessable(cam)
sec = b.add_track(unreal.MovieScene3DTransformTrack).add_section()
sec.set_range(0, P["frames"])
ch = sec.get_all_channels()  # location x y z, rotation roll pitch yaw, scale x y z
for k in P["keys"]:
    vals = [k["x"], k["y"], k["z"], k.get("roll", 0), k["pitch"], k["yaw"]]
    for c, v in zip(ch[:6], vals):
        c.add_key(unreal.FrameNumber(k["f"]), float(v), interpolation=unreal.MovieSceneKeyInterpolation.LINEAR)
cut = seq.add_track(unreal.MovieSceneCameraCutTrack).add_section()
cut.set_range(0, P["frames"])
cut.set_camera_binding_id(seq.get_binding_id(b))
unreal.EditorAssetLibrary.save_asset(full)

sub = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
q = sub.get_queue()
q.delete_all_jobs()
job = q.allocate_new_job(unreal.MoviePipelineExecutorJob)
job.set_editor_property("job_name", P["name"])
job.set_editor_property("sequence", unreal.SoftObjectPath(full + "." + P["name"]))
job.set_editor_property("map", unreal.SoftObjectPath(P["map"]))
cfg = job.get_configuration()
o = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
o.set_editor_property("output_directory", unreal.DirectoryPath(P["out"]))
o.set_editor_property("output_resolution", unreal.IntPoint(P["w"], P["h"]))
o.set_editor_property("file_name_format", "f.{frame_number}")
o.set_editor_property("zero_pad_frame_numbers", 4)
o.set_editor_property("override_existing_output", True)
cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
aa.set_editor_property("engine_warm_up_count", P["warmup"])
aa.set_editor_property("render_warm_up_count", P["warmup"])
aa.set_editor_property("render_warm_up_frames", True)
cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
for n, v in P["cvars"].items():
    cv.add_or_update_console_variable(n, float(v))
ex = unreal.MoviePipelinePIEExecutor()
ex.set_allow_using_unsaved_levels(True)
sub.render_queue_with_executor_instance(ex)
"started"
'''

_POLL = 'str(unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem).is_rendering())'


def _py(m, src):
    return json.loads(m.call(PY, "execute_python", script={"content": src, "language": "Python"}))["returnValue"]


def focal_for(hfov_deg):
    import math
    return SENSOR_W / 2 / math.tan(math.radians(hfov_deg) / 2)


def render_shot(m, name, out_dir, keys, frames=1, fps=30, hfov=50.0, res=(1080, 1920), cvars=None, warmup=48,
                lead=24, level="/Game/Tutorials/GodRays/L_GodRays_Barn", timeout=900):
    """Render one camera move. keys: [{"f", "x", "y", "z", "pitch", "yaw"}, ...] in sequence frames. Returns the file.

    lead: extra frames rendered on the first pose and thrown away. The volumetric fog smooths itself over its
    previous frames and MRQ's warm-up does not feed it, so the first ~15 frames after a cut are blocky.
    """
    keys = [dict(keys[0], f=0)] + [dict(k, f=k["f"] + lead) for k in keys]
    total = frames + lead
    frames_dir = os.path.join(out_dir, name + "_frames")
    shutil.rmtree(frames_dir, ignore_errors=True)
    os.makedirs(frames_dir, exist_ok=True)
    p = {"name": "Shot_" + name, "seq_dir": SEQ_DIR, "map": level + "." + level.rsplit("/", 1)[1],
         "out": frames_dir.replace("\\", "/"), "w": res[0], "h": res[1], "fps": fps, "frames": total,
         "keys": keys, "focal": focal_for(hfov), "sensor_w": SENSOR_W, "sensor_h": SENSOR_W * res[1] / res[0],
         "warmup": warmup, "cvars": {**CUT_SAMPLES, **(cvars or {})}}
    _py(m, _BUILD % json.dumps(p))
    t0, done = time.time(), False
    time.sleep(5)
    while time.time() - t0 < timeout:
        try:
            if _py(m, _POLL) == "False":
                done = True
                break
        except RuntimeError as e:  # the editor refuses tools during parts of the render
            if "slow task" not in str(e):
                raise
        time.sleep(3)
    if not done:
        raise TimeoutError(f"render {name} still running after {timeout}s")
    pngs = sorted(glob.glob(os.path.join(frames_dir, "f.*.png")))
    if len(pngs) < total:
        raise RuntimeError(f"render {name} wrote {len(pngs)} of {total} frames to {frames_dir}")
    for f in pngs[:lead]:
        os.remove(f)
    pngs = pngs[lead:]
    if frames <= 1:
        out = os.path.join(out_dir, name + ".png")
        shutil.copyfile(pngs[0], out)
    else:
        out = os.path.join(out_dir, name + ".mp4")
        first = int(os.path.basename(pngs[0]).split(".")[1])
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", str(first),
                        "-i", os.path.join(frames_dir, "f.%04d.png"), "-c:v", "libx264", "-crf", "14",
                        "-preset", "slow", "-pix_fmt", "yuv420p", out], check=True)
    return {"file": out, "frames": len(pngs), "secs": round(time.time() - t0, 1)}
