"""Controlled tag vocabulary.

Three facets, as requested:
  type      - what kind of paper it is (hardware / survey / simulator / dataset / ...)
  direction - the technical direction it works in
  technique - the core technical mechanism it uses

A *controlled* vocabulary (rather than free-form generation) is what makes the
tag cloud, tag filtering and per-tag trend analysis work: tags have to repeat
across papers to aggregate. Edit this file to retune, then run
`./arxiv-tracker tags --retag` to apply it to the whole library.

Each entry is:  name: (facet, tier, title_pattern | None, text_pattern | None)

  tier  specificity 1-4. Higher wins when trimming to MAX_TAGS, so
        "in-hand-manipulation" (4) beats a bare "manipulation" (1).
  title matching in the title counts TITLE_WEIGHT times an abstract mention.

All patterns are matched against LOWERCASED text, so write them lowercase.
"""

MAX_TAGS = 4
TITLE_WEIGHT = 4
TEXT_CAP = 3          # a term mentioned 10x is not 10x more relevant
QUOTA = {"type": 1, "direction": 2, "technique": 2}
# Floor on evidence: a title hit clears this at any tier, as do two or more
# abstract mentions from tier 2 up. Stops a single passing mention ("...improves
# inference efficiency...") from claiming a tag slot.
MIN_SCORE = 4

TAGS = {
    # ---------------- paper type (at most one) ----------------
    "survey": ("type", 4,
               r"\b(survey|review|roadmap|tutorial|overview)\b",
               r"\b(this (survey|review)|we (survey|review)|comprehensive (survey|review)"
               r"|systematic (review|survey)|literature review|we categoriz)\b"),
    "dataset": ("type", 3,
                r"\b(dataset|corpus|data ?set)\b",
                r"\bwe (introduce|present|release|collect|construct|curate|contribute)\b[^.]{0,70}"
                r"\bdataset\b|\b(new|novel|large-scale|first) dataset\b|\bdataset (of|with|containing)\b"),
    # "-Bench" is the usual suffix for benchmark releases (HomeSafe-Bench, ...).
    "benchmark": ("type", 3,
                  r"\b(benchmark|evaluation suite|challenge)\b|-bench\b|\bbench\b",
                  r"\bwe (introduce|present|propose|release|build|establish)\b[^.]{0,70}"
                  r"\bbenchmark\b|\b(new|novel|first) benchmark\b|\bbenchmark (suite|for evaluating)\b"),
    "simulator": ("type", 4,
                  r"\b(simulator|simulation (platform|environment|framework|suite|benchmark)"
                  r"|physics engine)\b",
                  r"\bwe (introduce|present|build|develop|release)\b[^.]{0,70}"
                  r"\b(simulator|simulation (platform|environment|framework))\b"
                  r"|\b(physics|gpu)-(based|accelerated) simulat|\bsimulation platform\b"
                  r"|\bphysics engine\b|\bdifferentiable (physics|simulat\w*)\b"),
    "hardware": ("type", 4,
                 r"\b(gripper|glove|exoskeleton|end-effector|actuator|wearable|sensor|device|mechanism)\b",
                 r"\bwe (design|built|build|fabricat|develop|prototyp)\w*\b[^.]{0,80}"
                 r"\b(gripper|hand|glove|exoskeleton|sensor|end-effector|actuator|device|platform)\b"
                 r"|\b(mechanical|hardware) design\b|\b3d-?printed\b|\bfabricat(e|ed|ion)\b"
                 r"|\blow-cost (hand|gripper|device|platform|system)\b|\bdegrees? of freedom\b.*\bdesign\b"),
    # "framework" is excluded on purpose - in this field almost every method
    # paper calls itself a framework.
    "software-library": ("type", 4,
                         r"\b(library|toolkit|toolbox|codebase|bindings|sdk)\b",
                         r"\bopen-?source (library|toolkit|toolbox|codebase|implementation)\b"
                         r"|\bwe release\b[^.]{0,60}\b(library|toolkit|toolbox|codebase|package)\b"
                         r"|\bpython (library|package|bindings)\b|\bsoftware (library|stack|package)\b"),
    "system": ("type", 2,
               r"\b(system|pipeline|platform)\b",
               r"\b(integrated|complete|end-to-end|autonomous|deployed|full-stack) system\b"
               r"|\bsystem (design|architecture|integration)\b|\breal-world deployment\b"
               r"|\bwe deploy\b|\bdeployed (on|in|to)\b"),
    # Question words are anchored to the start of the title: "Do VLAs really...?"
    # is an analysis paper, "Learning What Matters..." is not.
    "analysis": ("type", 3,
                 r"\b(analysis|empirical|study|investigation|rethinking|revisiting"
                 r"|understanding|position paper|a closer look)\b"
                 r"|^\W*(do|does|did|why|is|are|can|should|how|what|when|which)\b",
                 r"\b(empirical (study|analysis|investigation)|we (study|analyz|investigat|examine)"
                 r"|systematic (study|analysis|evaluation)|position paper|we ask|our analysis reveals"
                 r"|we find that)\b"),
    # ---------------- technical direction (at most two) ----------------
    "manipulation": ("direction", 1, r"\bmanipulat\w*\b", r"\bmanipulat(ion|e|es|ing)\b"),
    "dexterous-hand": ("direction", 3, r"\bdexterous\b|\bdexterity\b",
                       r"\bdexterous\b|\bmulti-?finger\w*\b|\banthropomorphic hand\b"
                       r"|\b(shadow|allegro|leap|inspire) hand\b|\bfive-finger\b"),
    "grasping": ("direction", 2, r"\bgrasp\w*\b", r"\bgrasp(ing|s|ed)?\b|\bprehensil\w*\b"),
    "in-hand-manipulation": ("direction", 4, r"\bin-?hand\b",
                             r"\bin-?hand (manipulation|rotation|reorientation|translation)\b"
                             r"|\bfinger gaiting\b|\bobject reorientation\b"),
    "bimanual": ("direction", 3, r"\b(bimanual|dual-?arm|two-?arm)\b",
                 r"\b(bimanual|dual-?arm|two-?arm|two-?handed)\b|\bboth (hands|arms)\b"),
    "mobile-manipulation": ("direction", 4, r"\b(mobile manipulat|loco-?manipulat)\w*\b",
                            r"\bmobile manipulat\w*\b|\bloco-?manipulat\w*\b|\bmobile (robot|base)\b"),
    "humanoid": ("direction", 3, r"\bhumanoid\b", r"\bhumanoid\b"),
    "locomotion": ("direction", 3, r"\b(locomotion|walking|quadruped|bipedal|gait)\b",
                   r"\blocomotion\b|\bquadruped\w*\b|\bbipedal\b|\bgait\b|\bwalking (policy|controller)\b"),
    "whole-body-control": ("direction", 4, r"\bwhole-?body\b",
                           r"\bwhole-?body (control|motion|manipulation|tracking|coordination)\b"),
    "navigation": ("direction", 3, r"\bnavigat\w*\b",
                   r"\bnavigat(ion|e|ing)\b|\bpoint-?goal\b|\bvision-and-language navigation\b"),
    "hand-object-interaction": ("direction", 3, r"\bhand-?object\b|\bhoi\b",
                                r"\bhand-?object\b|\bhand object (interaction|pose|contact)\b"
                                r"|\bhuman-?object interaction\b"),
    "human-motion": ("direction", 3, r"\b(human motion|motion capture|mocap|human pose|body pose)\b",
                     r"\bhuman motion\b|\bmotion capture\b|\bmocap\b|\bsmpl(-x)?\b"
                     r"|\b(human|body|whole-body) pose\b|\bhuman mesh\b"),
    "egocentric": ("direction", 3, r"\b(egocentric|first-?person|head-?mounted|ego)\b",
                   r"\begocentric\b|\bfirst-?person\b|\bhead-?mounted\b|\bego4d\b|\bego-?exo\b"),
    "teleoperation": ("direction", 3, r"\bteleoperat\w*\b",
                      r"\bteleoperat(ion|ed|or|ing)\b|\bhuman-in-the-loop\b|\bremote (control|operation)\b"),
    "cross-embodiment": ("direction", 4, r"\bcross-?embodiment\b|\bembodiment\b",
                         r"\bcross-?embodiment\b|\bembodiment gap\b|\bmulti-?embodiment\b"
                         r"|\bcross-?robot\b|\bheterogeneous (robot|embodiment)\b"),
    "sim2real": ("direction", 3, r"\b(sim-?to-?real|sim2real)\b",
                 r"\bsim-?to-?real\b|\bsim2real\b|\breality gap\b|\bdomain randomi[sz]ation\b"),
    "tactile-sensing": ("direction", 3, r"\b(tactile|touch|force sens\w*)\b",
                        r"\btactile\b|\btouch sens\w*\b|\bforce sens\w*\b|\bgelsight\b"
                        r"|\bpressure distribution\b|\bproprioception\b"),
    "force-control": ("direction", 4, r"\b(force|impedance|compliant|wrench)\b",
                      r"\bforce control\b|\bimpedance control\b|\bcompliant\w* control\b"
                      r"|\badmittance\b|\bwrench\b|\bforce feedback\b"),
    "contact-rich": ("direction", 3, r"\bcontact\b",
                     r"\bcontact-?rich\b|\bcontact (dynamics|model|reasoning|planning|anchor)\w*\b"),
    "deformable-objects": ("direction", 4,
                           r"\b(deformable|cloth|garment|fabric|rope|liquid|granular|soft)\b",
                           r"\bdeformable\b|\bcloth\b|\bgarment\b|\bfabric\b|\brope\b"
                           r"|\bliquid\b|\bgranular\b|\bsoft (object|body|material)\b"),
    "articulated-objects": ("direction", 4, r"\barticulated\b",
                            r"\barticulated object\b|\bjoint (estimation|parameter|axis)\b"
                            r"|\bkinematic structure\b|\bpart-?level\b"),
    "assembly": ("direction", 4, r"\b(assembly|insertion|peg-in-hole)\b",
                 r"\bassembl(y|e|ing)\b|\binsertion task\b|\bpeg-?in-?hole\b|\bconnector insertion\b"),
    "tool-use": ("direction", 4, r"\btool\b",
                 r"\btool (use|using|manipulation|affordance)\b|\buse of tools\b|\btool-?use\b"),
    "long-horizon": ("direction", 3, r"\blong-?horizon\b",
                     r"\blong-?horizon\b|\bmulti-?stage task\w*\b|\bmulti-?step task\w*\b"
                     r"|\btask decomposition\b"),
    "affordance": ("direction", 4, r"\baffordance\b", r"\baffordance\w*\b"),
    # Deliberately narrow: a bare "3D" in the title usually means 3D perception
    # or 3D asset generation, not reconstruction.
    "3d-reconstruction": ("direction", 3,
                          r"\breconstruct\w*\b|\b3d (scene|geometry|shape|surface|mesh)\b"
                          r"|\bmulti-?view\b|\bsfm\b|\bphotogrammetr\w*\b",
                          r"\b(3d|scene|surface|mesh|shape|human|hand|object) reconstruction\b"
                          r"|\bmulti-?view stereo\b|\bstructure from motion\b"
                          r"|\breconstruct\w*\b[^.]{0,30}\b(3d|scene|geometry|shape|surface|mesh)\b"),
    "4d-dynamic-scene": ("direction", 4, r"\b4d\b|\bdynamic scene\b",
                         r"\b4d\b|\bdynamic (scene|reconstruction)\b|\bspatio-?temporal reconstruction\b"),
    "pose-estimation": ("direction", 3, r"\bpose estimation\b|\bkeypoint\b",
                        r"\bpose estimation\b|\b6-?dof pose\b|\bkeypoint (detection|estimation)\b"
                        r"|\bobject pose\b"),
    "depth-estimation": ("direction", 4, r"\b(depth|stereo|disparity)\b",
                         r"\bdepth estimation\b|\bmonocular depth\b|\bmetric depth\b"
                         r"|\bdepth prediction\b|\bstereo (matching|depth)\b|\bdisparity\b"),
    "event-camera": ("direction", 4, r"\bevent-?(based|camera)\b|\bneuromorphic\b",
                     r"\bevent-?based\b|\bevent camera\w*\b|\bneuromorphic\b|\bevent stream\w*\b"),
    "wearable-sensing": ("direction", 4,
                         r"\b(wearable|imu|smart glasses|glove|exoskeleton|on-?body)\b",
                         r"\bwearable\w*\b|\bimu\b|\binertial (sensor|measurement)\w*\b"
                         r"|\bsmart glasses\b|\bemg\b|\bon-?body sensor\w*\b"),
    "visual-tracking": ("direction", 3, r"\btracking\b|\btracker\b",
                        r"\b(object|hand|motion|6-?dof|point|multi-?object) tracking\b"
                        r"|\btracker\b|\btrack\w* (the )?(object|hand|motion)\b"),
    "segmentation": ("direction", 3, r"\bsegment\w*\b",
                     r"\bsegmentation\b|\bsegment anything\b|\bmask prediction\b"),
    "object-detection": ("direction", 3, r"\bobject detection\b|\bdetector\b|\b(2d|3d) detection\b",
                         r"\bobject detection\b|\bbounding box\w*\b|\b(2d|3d) detection\b"
                         r"|\bdetector\b"),
    "slam": ("direction", 4, r"\b(slam|odometry|localization)\b",
             r"\bslam\b|\bvisual odometry\b|\bcamera (tracking|localization|pose estimation)\b"),
    "autonomous-driving": ("direction", 4, r"\b(driving|autonomous vehicle)\b",
                           r"\bautonomous driving\b|\bself-?driving\b|\bdriving (scenario|scene|policy)\b"),
    "data-collection": ("direction", 3, r"\bdata collection\b|\bdemonstration\w*\b",
                        r"\bdata collection\b|\bcollect\w* (demonstration|data|trajector)\w*\b"
                        r"|\bdemonstration collection\b|\bhuman demonstration\w*\b"),
    "data-generation": ("direction", 3, r"\b(data generation|synthetic|augmentation)\b",
                        r"\bdata generation\b|\bsynthetic data\b|\bdata augmentation\b"
                        r"|\bauto(matic|mated)? (annotation|labeling|labelling)\b|\bscalable data\b"),
    "safety-robustness": ("direction", 3, r"\b(safe|safety|unsafe|robustness|adversarial|hazard\w*)\b",
                          r"\bsafety (constraint|guarantee|critical|filter|evaluation)\b|\bsafe control\b"
                          r"|\bunsafe\b|\bhazard\w*\b|\brobustness\b|\badversarial\b"
                          r"|\bout-?of-?distribution\b|\bperturbation\w*\b"),
    "failure-recovery": ("direction", 4, r"\b(failure|recovery)\b",
                         r"\bfailure (recovery|detection|mode|case)\w*\b|\brecover\w* from\b"
                         r"|\berror recovery\b|\bretry\b"),
    "scene-understanding": ("direction", 3, r"\bscene (understanding|graph)\b|\bspatial reasoning\b",
                            r"\bscene understanding\b|\bscene graph\b|\bspatial reasoning\b"
                            r"|\bsemantic map\w*\b|\bspatial grounding\b"),
    # ---------------- core technique (at most two) ----------------
    "vla": ("technique", 3, r"\b(vision-?language-?action|vlas?)\b",
            r"\bvision-?language-?action\b|\bvlas?\b"),
    "world-model": ("technique", 3, r"\bworld[-\s]?(action[-\s])?models?\b|\bwam\b",
                    r"\bworld[-\s]?(action[-\s])?models?\b|\bwam\b|\blearned dynamics model\w*\b"
                    r"|\bpredictive model of\b|\bfuture (frame|state) prediction\b"),
    "diffusion-policy": ("technique", 4, r"\bdiffusion policy\b", r"\bdiffusion polic(y|ies)\b"),
    "diffusion": ("technique", 2, r"\b(diffusion|denoising)\b",
                  r"\bdiffusion (model|transformer|process|prior)\w*\b|\bdenois\w*\b"
                  r"|\bddpm\b|\bscore-?based\b|\blatent diffusion\b"),
    "flow-matching": ("technique", 4, r"\bflow matching\b|\brectified flow\b",
                      r"\bflow matching\b|\brectified flow\b|\bflow-?based polic\w*\b"),
    "reinforcement-learning": ("technique", 2, r"\b(reinforcement learning|rl)\b",
                               r"\breinforcement learning\b|\brl\b|\bppo\b|\bq-?learning\b"
                               r"|\bpolicy gradient\b|\breward (function|model|design|shaping)\b"),
    "imitation-learning": ("technique", 3, r"\b(imitation|behavior clon\w*|demonstration)\b",
                           r"\bimitation learning\b|\bbehavio(u)?r clon\w*\b"
                           r"|\blearning from demonstration\w*\b|\blfd\b"),
    "vlm": ("technique", 3, r"\b(vision-language model|vlm|mllm|clip)\b",
            r"\bvision-?language model\w*\b|\bvlm\b|\bclip\b|\bmllm\b"
            r"|\bmultimodal large language model\w*\b"),
    "llm": ("technique", 3, r"\b(large language model|llm|gpt)\b",
            r"\blarge language model\w*\b|\bllm\b|\bgpt-?\d\b"),
    "foundation-model": ("technique", 3, r"\b(foundation model|generalist)\b",
                         r"\bfoundation model\w*\b|\bgeneralist (polic|model|agent|robot)\w*\b"
                         r"|\bgeneral-?purpose (polic|model)\w*\b"),
    "transformer": ("technique", 2, r"\b(transformer|vit|attention)\b",
                    r"\btransformer\w*\b|\battention (mechanism|module|layer)\b|\bvit\b"),
    "gaussian-splatting": ("technique", 4, r"\b(gaussian splat\w*|3dgs|4dgs)\b",
                           r"\bgaussian splat\w*\b|\b3dgs\b|\b4dgs\b"),
    "nerf": ("technique", 4, r"\b(nerf|neural radiance)\b", r"\bnerf\b|\bneural radiance field\w*\b"),
    "point-cloud": ("technique", 3, r"\b(point cloud|voxel|pointnet)\b",
                    r"\bpoint cloud\w*\b|\bpointnet\b|\bvoxel\w*\b"),
    "self-supervised": ("technique", 3, r"\b(self-supervised|contrastive|masked|jepa)\b",
                        r"\bself-?supervised\b|\bcontrastive learning\b|\bmasked (autoencod|image|model)\w*\b"
                        r"|\bjepa\b|\bunsupervised representation\b"),
    "distillation": ("technique", 4, r"\bdistill\w*\b", r"\b(knowledge )?distill\w*\b"),
    # Deliberately excludes a bare "efficient" - too common in titles to mean
    # the paper is actually about inference cost.
    "inference-acceleration": ("technique", 3,
                               r"\b(real-?time|latency|accelerat\w*|speed-?up|throughput"
                               r"|fast|turbo|quantiz\w*|lightweight)\b",
                               r"\binference (speed|accelerat\w*|latency|efficienc\w*|time)\b"
                               r"|\breal-?time inference\b|\bspeed-?up\b|\bquantiz\w*\b|\bpruning\b"
                               r"|\bkv ?cach\w*\b|\bfaster (inference|than)\b|\bhigh-?frequency control\b"),
    "motion-retargeting": ("technique", 4, r"\bretarget\w*\b",
                           r"\bretarget(ing|ed|s)?\b|\bmotion transfer\b|\bkinematic mapping\b"),
    "motion-planning": ("technique", 3, r"\b(motion planning|mpc|trajectory optimization)\b",
                        r"\bmotion planning\b|\btrajectory optimization\b|\brrt\b"
                        r"|\bmodel predictive control\b|\bmpc\b|\bcollision avoidance\b"),
    "video-generation": ("technique", 3, r"\bvideo (generation|diffusion|prediction|synthesis)\b",
                         r"\bvideo (generation|diffusion|prediction|synthesis|generator)\b"
                         r"|\bgenerat\w* video\w*\b|\bvideo world model\b"),
    "representation-learning": ("technique", 3,
                                r"\b(representation|latent|embedding)\b",
                                r"\brepresentation learning\b|\bvisual representation\w*\b"
                                r"|\blatent (space|representation|action|dynamic)\w*\b"
                                r"|\bfeature (learning|extractor)\b"),
    "pretraining": ("technique", 3, r"\bpre-?train\w*\b",
                    r"\bpre-?train(ing|ed)?\b|\bpre-?training (data|objective|stage)\b"),
    "test-time-scaling": ("technique", 4, r"\btest-?time\b|\binference-?time\b",
                          r"\btest-?time (scaling|compute|adaptation|training|search)\b"
                          r"|\binference-?time (scaling|search|compute)\b"),
    "mixture-of-experts": ("technique", 4, r"\b(mixture of experts|moe)\b",
                           r"\bmixture of experts\b|\bmoe\b|\bexpert rout\w*\b"),
    "chain-of-thought": ("technique", 4, r"\b(chain-of-thought|cot|reasoning)\b",
                         r"\bchain-?of-?thought\b|\bcot\b|\breasoning (trace|chain|step)\w*\b"
                         r"|\bembodied reasoning\b|\bstep-?by-?step reasoning\b"),
    "scaling-laws": ("technique", 4, r"\bscaling law\w*\b|\bscaling\b",
                     r"\bscaling law\w*\b|\bdata scaling\b|\bscaling (behavio|trend|propert)\w*\b"
                     r"|\bscales? with (data|model|compute)\b"),
}

DEFAULT_TYPE = "algorithm"   # assigned when no other type tag fires

FACETS = ("type", "direction", "technique")


def all_tag_names():
    return sorted(TAGS) + [DEFAULT_TYPE]


def facet_of(tag):
    if tag == DEFAULT_TYPE:
        return "type"
    entry = TAGS.get(tag)
    return entry[0] if entry else "custom"
