from copy import deepcopy

from agent.completion import analysis_completion, with_completion


def report():
    return {
        "analysis_mode": "expert_cards",
        "status": "partial",
        "sources": [{"source_id": "a"}, {"source_id": "b"}],
        "facts": [{"id": "F1", "evidence": [{"source_id": "a"}]}],
        "expert_cards": [{"id": "I1", "fact_ids": ["F1"]}],
        "strategy_cards": [{"id": "I101", "fact_ids": []}],
        "trace": [],
        "limitations": ["Платежи не доказывают поставку.", "Статья b: только заголовок."],
    }


def test_data_caveats_and_unused_publication_do_not_mean_incomplete_analysis():
    result = analysis_completion(report())
    assert result["status"] == "completed"
    assert result["coverage"]["supporting_publications"] == 1
    assert result["coverage"]["publications_without_facts"] == ["b"]


def test_actual_uninterpreted_fact_or_execution_error_is_partial():
    item = report()
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    assert analysis_completion(item)["status"] == "partial"
    item = report()
    item["trace"] = [{"role": "strategist", "error": "gateway_unavailable"}]
    assert analysis_completion(item)["status"] == "partial"


def test_reading_saved_summary_only_refreshes_metadata_without_mutating_cards():
    result = {"expert_analysis": report(), "expert_sections": [{"text": "проверенный текст"}]}
    before = deepcopy(result)
    refreshed = with_completion(result)
    assert result == before
    assert refreshed["expert_analysis"]["expert_cards"] == before["expert_analysis"]["expert_cards"]
    assert refreshed["expert_analysis"]["status"] == "completed"
    assert refreshed["expert_sections"] == before["expert_sections"]


def test_no_verified_news_with_available_sources_is_not_a_completed_news_analysis():
    item = report()
    item["facts"] = []
    item["expert_cards"] = [{"id": "I1", "fact_ids": []}]
    assert analysis_completion(item)["status"] == "partial"


def test_fact_interpreted_by_approved_strategy_is_not_falsely_marked_missing():
    item = report()
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    item["strategy_cards"][0]["fact_ids"] = ["F1", "F2"]
    result = analysis_completion(item)
    assert result["status"] == "completed"
    assert result["coverage"]["interpreted_facts"] == 2
    assert result["coverage"]["uninterpreted_fact_ids"] == []


def test_additional_detail_of_already_interpreted_publication_does_not_require_new_opinion():
    item = report()
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "a"}]})
    result = analysis_completion(item)
    assert result["status"] == "completed"
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["directly_referenced_facts"] == 1


def test_recovered_batch_failure_does_not_mark_finished_report_partial():
    item = report()
    item["trace"] = [
        {"role": "reasoned_reviewer", "error": "incomplete_completion", "recovered": True}
    ]
    assert analysis_completion(item)["status"] == "completed"


def test_verified_details_from_same_event_do_not_require_duplicate_opinions():
    item = report()
    item["sources"] = [
        {"source_id": "a", "cluster_id": "event-1"},
        {"source_id": "b", "cluster_id": "event-1"},
    ]
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    result = analysis_completion(item)
    assert result["status"] == "completed"
    assert result["coverage"]["uninterpreted_fact_ids"] == []


def test_equal_titles_do_not_merge_independent_events():
    item = report()
    item["sources"] = [
        {"source_id": "a", "title": "News", "cluster_id": "event-1"},
        {"source_id": "b", "title": "News", "cluster_id": "event-2"},
    ]
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    assert analysis_completion(item)["coverage"]["uninterpreted_fact_ids"] == ["F2"]


def test_excluded_after_two_attempts_is_not_an_unfinished_analysis():
    item = report()
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    item["excluded_events"] = [{"id": "I2", "fact_ids": ["F2"], "attempts": 2}]
    result = analysis_completion(item)
    assert result["status"] == "completed"
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["excluded_fact_ids"] == ["F2"]
    assert result["coverage"]["interpreted_facts"] == 1
    assert result["coverage"]["verified_facts"] == 2


def test_first_rejection_cannot_be_relabelled_as_terminal_exclusion():
    item = report()
    item["facts"].append({"id": "F2", "evidence": [{"source_id": "b"}]})
    item["excluded_events"] = [{"id": "I2", "fact_ids": ["F2"], "attempts": 1}]
    assert analysis_completion(item)["status"] == "partial"
    assert analysis_completion(item)["coverage"]["uninterpreted_fact_ids"] == ["F2"]
