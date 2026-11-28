from tools.evaluate_dataset import score

def test_tag_metrics_report_misses_and_extras():
    result=score(["PIT-101","XV-201"],["pit-101","XV-202"])
    assert result["tp"]==1 and result["fp"]==1 and result["fn"]==1
    assert result["missed_tags"]==["XV-201"]
    assert result["extra_tags"]==["XV-202"]
