"""Check the announcement boundary in real Qt. No screen reader required."""

from unittest.mock import patch

from lab.panel import Panel
from lab.studio import application


def main():
    app = application()
    bar = Panel("Practice", "Local", lambda *_: None, with_voice=True)
    bar.show()
    app.processEvents()
    with patch("lab.panel.QAccessible") as client:
        notices = []
        client.isActive.return_value = True
        client.updateAccessibility.side_effect = lambda event: notices.append(event.message())
        bar.set_state("teaching", True, True)
        bar.message("Aftertouch resume now")
        assert notices == ["You have control."]
        assert bar.detail.accessibleName() == "Aftertouch resume now"
        bar.receipt("verified")
        assert notices[-1] == "Result verified."
        bar.set_state("listening", False, False)
        bar.receipt("verified")
        bar.set_state("paused", False, False)
        assert len(notices) == 2
        bar.action("settings")
        bar.large.setChecked(True)
        app.processEvents()
        for control in (bar.headset, bar.park, bar.hands_free, bar.still):
            assert control.isVisible()
            assert bar.rect().contains(control.mapTo(bar, control.rect().bottomRight()))
        bar.headset.setChecked(True)
        bar.set_state("listening", False, False)
        bar.receipt("question")
        bar.receipt("uncertain")
        assert len(notices) == 2
        bar.receipt("verified")
        assert len(notices) == 3 and notices[-1] == "Result verified."
        bar.set_state("disconnected", True, True)
        assert not bar.headset.isChecked()
    bar.close()


if __name__ == "__main__":
    main()
