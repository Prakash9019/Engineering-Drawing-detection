from tools.evaluate_dataset import character_error_rate, evaluate_records, tag_score

def test_tag_metrics_report_misses_and_extras():
    result=tag_score(["PIT-101","XV-201"],["pit-101","XV-202"])
    assert result["tp"]==1 and result["fp"]==1 and result["fn"]==1
    assert result["missed_tags"]==["XV-201"] and result["extra_tags"]==["XV-202"]

def test_character_error_rate_reports_edit_distance():
    result=character_error_rate("PIT-101","PIT-10I")
    assert result["edit_distance"]==1 and result["cer"]==1/7

def test_benchmark_reports_optional_stage_slices_and_ocr():
    report=evaluate_records([{
      "drawing_id":"drawing-1",
      "ground_truth_tags":["PIT-101"],"predicted_tags":["PIT-101","XV-1"],
      "ground_truth_text":"Pump pressure","predicted_text":"Pump presure",
      "stages":[{"stage":"step5a","expected":["PIT-101"],"predicted":["PIT-101"]}]
    }])
    assert report["aggregate"]["precision"]==0.5
    assert report["per_stage"]["step5a"]["recall"]==1.0
    assert report["ocr"]["cer"]>0
