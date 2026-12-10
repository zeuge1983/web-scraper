from manualgen.extract import ICON_NOTE_PREFIX, recall_blocks
from manualgen.models import Block

HTML = """<html><body>
<h3>encoders and buttons</h3>
<p>The two central encoders can target a number of parameters, see <a href="#x">selection</a>.</p>
<h3>bank</h3>
<div class="tdiv"><img src="up.svg"><img src="down.svg"></div>
<p class="modes">- filterbank feedback structure with comb swarm - WARP: noisy</p>
</body></html>"""


def test_recall_recovers_dropped_text_and_icon_runs():
    kept = [Block(id="S01-b0001", source_id="S01", kind="paragraph",
                  text="- filterbank feedback structure with comb swarm - WARP: noisy")]
    res = recall_blocks(HTML, kept)
    texts = [r["text"] for r in res]
    assert any(t.startswith("[recovered] The two central encoders") for t in texts)
    icon = [r for r in res if r["text"].startswith(ICON_NOTE_PREFIX)]
    assert len(icon) == 1 and icon[0]["text"].endswith("up.svg, down.svg]") and icon[0]["section"] == "bank"
    # text trafilatura already kept is not duplicated
    assert not any(t.startswith("[recovered] - filterbank") for t in texts)
