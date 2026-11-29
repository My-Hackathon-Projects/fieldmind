"""Every requirement with its source document and the check that decides it."""

from pipeline.requirements import distillation, offline, partners, rules, track
from pipeline.requirements.model import Check, Entry, Requirement

TRACK = "Going Offline track (distil labs hackathon guide, docs/workshop-transcript.md)"
WORKSHOP = "docs/workshop-transcript.md"
HACKATHON_GUIDE = "distil labs hackathon guide (installed with distil skill install)"
PROOF = "Proof of distillation (distil/provenance.json)"
PARTNER = "Big Berlin Hack partner technologies (README.md, Partner technologies)"
RULES = "Big Berlin Hack rules (docs/architecture.md, Hackathon requirements)"
OFFLINE = "FieldMind offline claim (README, What runs offline)"
DATA = "Volve data licence (NOTICE)"


def _entry(key: str, source: str, text: str, check: Check) -> Entry:
    return Entry(Requirement(key, source, text), check)


REQUIREMENTS = (
    _entry("TRACK-1", TRACK, "The model is trained on the distil labs platform",
           distillation.ids_recorded),
    _entry("TRACK-2", WORKSHOP, "Teacher, base model and fine-tuned student are compared on the "
           "same held-out data", track.compared_on_same_data),
    _entry("TRACK-3", WORKSHOP, "Lift over the base model is reported (40% of judging)",
           track.lift_reported),
    _entry("TRACK-4", WORKSHOP, "The final model runs on the team's own hardware",
           offline.runs_on_own_hardware),
    _entry("TRACK-5", f"{WORKSHOP}; docs/architecture.md, Hackathon requirements",
           "The hardware is stated at submission (chip, RAM and phone)", track.hardware_stated),
    _entry("TRACK-6", WORKSHOP, "Thinking is the same in training and in use",
           track.thinking_consistent),
    _entry("TRACK-7", WORKSHOP, "The effect of quantisation is measured",
           track.quantisation_measured),
    _entry("TRACK-8", HACKATHON_GUIDE, "The laptop model is checked against the platform's "
           "predictions", track.parity_measured),
    _entry("TRACK-9", HACKATHON_GUIDE, "One change per iteration, recorded",
           track.one_change_per_iteration),
    _entry("TRACK-10", HACKATHON_GUIDE, "Teacher mistakes are checked in the student",
           track.teacher_errors_measured),
    _entry("TRACK-11", HACKATHON_GUIDE, "The demo shows the student's score next to the "
           "teacher's", track.student_against_teacher),
    _entry("PROOF-1", PROOF, "Model ids, training run ids, configs and costs are recorded",
           distillation.configs_recorded),
    _entry("PROOF-2", PROOF, "The downloaded adapter (model.tar, model-adapter) is traced by "
           "sha256", distillation.adapter_traced),
    _entry("PROOF-3", PROOF, "The merged weights and both GGUFs are traced by sha256 to the "
           "shipped files", distillation.gguf_traced),
    _entry("PROOF-4", PROOF, "Rebuilding from model.tar reproduces the shipped GGUFs",
           distillation.rebuild_reproduces),
    _entry("PROOF-5", PROOF, "The shipped weights differ from the base model",
           distillation.weights_differ),
    _entry("PROOF-6", PROOF, "The shipped model behaves differently from the base model",
           distillation.behaviour_differs),
    _entry("PARTNER-1", PARTNER, "distil labs is used", partners.partner_check(partners.DISTIL)),
    _entry("PARTNER-2", PARTNER, "Gradium is used", partners.partner_check(partners.GRADIUM)),
    _entry("PARTNER-3", PARTNER, "ClickHouse is used",
           partners.partner_check(partners.CLICKHOUSE)),
    _entry("PARTNER-4", PARTNER, "Tavily is used", partners.partner_check(partners.TAVILY)),
    _entry("PARTNER-5", PARTNER, "Aikido is used", partners.aikido),
    _entry("RULE-1", RULES, "At least 4 partner technologies are used", partners.at_least_four),
    _entry("RULE-2", RULES, "The source is in a public GitHub repository",
           rules.public_repository),
    _entry("RULE-3", RULES, "The README has setup steps", rules.readme_setup),
    _entry("RULE-4", RULES, "Every API, framework and tool used is documented",
           rules.every_tool_documented),
    _entry("RULE-5", RULES, "A 2-minute video demo is submitted", rules.video),
    _entry("RULE-6", RULES, "The Aikido security report is submitted", rules.aikido_report),
    _entry("RULE-7", RULES, "The team has at most 5 people", rules.team_size),
    _entry("RULE-8", RULES, "The project is built during the hackathon",
           rules.built_at_hackathon),
    _entry("DATA-1", DATA, "The Volve data is credited to Equinor under the Equinor Open Data "
           "Licence in the README and NOTICE", rules.volve_attributed),
    _entry("OFFLINE-1", OFFLINE, "Every feature works with outbound network denied",
           offline.runs_offline),
)
