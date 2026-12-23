import pytest

from agent_tracer.export.sharegpt import trajectory_to_record


def _traj():
    return {
        "task_id": "t1",
        "metadata": {
            "system_prompt": "be an agent",
            "model": {"model_name": "m", "reasoning_key": "reasoning"},
            "tools": [{"type": "function", "function": {"name": "submit"}}],
            "timestamp_start": "2026-08-06T10:00:00+00:00",
            "timestamp_end": "2026-08-06T10:00:30+00:00",
            "total_tokens": {"input": 100, "reasoning": 30, "answer": 20},
        },
        "events": [
            {"event_type": "task", "data": {"content": "solve it"}, "agent_id": "a0"},
            {"event_type": "thinking", "data": {"content": "hmm"}, "agent_id": "a0"},
            {
                "event_type": "model_response",
                "data": {
                    "turn": 1,
                    "content": None,
                    "tool_calls": [
                        {
                            "tool_call_id": "c1",
                            "name": "submit",
                            "arguments": {"answer": "42"},
                        }
                    ],
                },
                "agent_id": "a0",
            },
            {"event_type": "tool_call", "data": {"name": "submit"}, "agent_id": "a0"},
            {
                "event_type": "injected_turn_warning",
                "data": {"content": "You have 1 turns remaining"},
                "agent_id": "a0",
            },
            {
                "event_type": "tool_result",
                "data": {
                    "tool_call_id": "c1",
                    "name": "submit",
                    "content": "42",
                    "success": True,
                },
                "agent_id": "a0",
            },
            {"event_type": "submission", "data": {"answer": "42"}, "agent_id": "a0"},
        ],
        "result": {
            "exit_status": "submitted",
            "attempt": 1,
            "evaluation": {"correct": True, "score": 1.0, "details": None},
        },
    }


class TestShareGPTRecord:
    def test_schema_shape(self):
        record = trajectory_to_record(_traj(), split="train", category="agent")
        assert sorted(record) == [
            "category",
            "conversations",
            "extra",
            "source",
            "tools",
        ]
        assert record["source"]["provider"] is None
        assert record["source"]["synthetic"]["synth"] is True
        assert record["extra"]["usage"] == {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
        }
        assert record["extra"]["steps"] == 1
        assert record["extra"]["duration_s"] == 30.0

    def test_conversation_roles_and_thinking(self):
        conv = trajectory_to_record(_traj())["conversations"]
        assert [m["role"] for m in conv] == ["system", "user", "assistant", "tool"]
        assistant = conv[2]
        assert assistant["thinking"] == "hmm"
        assert isinstance(assistant["tool_calls"][0]["function"]["arguments"], str)

    def test_injected_turns_never_exported(self):
        conv = trajectory_to_record(_traj())["conversations"]
        assert not any("turns remaining" in (m.get("content") or "") for m in conv)


class TestExportCli:
    def test_empty_directory_exits_2_and_writes_nothing(self, tmp_path):
        from click.testing import CliRunner

        from agent_tracer.run.cli import main

        out = tmp_path / "dataset.jsonl"
        result = CliRunner().invoke(
            main, ["export", "-t", str(tmp_path), "-o", str(out)]
        )

        assert result.exit_code == 2
        assert "no trajectory files" in result.output
        assert "results/trajectories" in result.output
        assert not out.exists()

    @pytest.mark.parametrize("export_format", ["sharegpt", "hf"])
    def test_all_trajectories_filtered_out_still_succeeds(
        self, tmp_path, export_format
    ):
        import json

        from click.testing import CliRunner

        from agent_tracer.run.cli import main

        error_traj = _traj()
        error_traj["result"]["exit_status"] = "error"
        (tmp_path / "run1.traj.json").write_text(json.dumps(error_traj))
        out = tmp_path / ("hf" if export_format == "hf" else "dataset.jsonl")

        result = CliRunner().invoke(
            main, ["export", "-t", str(tmp_path), "-F", export_format, "-o", str(out)]
        )

        assert result.exit_code == 0
        assert "exported 0 records" in result.output
        assert out.exists()
        if export_format == "hf":
            from datasets import load_from_disk

            dataset = load_from_disk(str(out))
            assert dataset.num_rows == 0
            assert dataset.column_names == list(trajectory_to_record(_traj()))
