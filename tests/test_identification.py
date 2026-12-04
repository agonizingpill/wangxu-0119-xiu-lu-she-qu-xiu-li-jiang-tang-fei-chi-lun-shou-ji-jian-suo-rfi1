from runtime.errors import BusinessError
from tests.workshop import WorkshopCase


class IdentificationTests(WorkshopCase):
    def start(self,**fields):
        result=self.query("spur",**fields)
        return result,self.call("clue-question",{"search":result["search"]},"viewer")

    def extra_spur(self,serial,material):
        self.call("accession",{"serial":serial,"label":f"{material} spur gear","material":material,
                               "provenance":f"{material} bench","sponsor":"Extra Collection",
                               "labels":["spur"]})
        note=self.call("notebook-draft",{"notebook":f"NOTE-{serial}","serial":serial,"theme":"THEME-EDGE",
                                         "title":f"{material} spur note","excerpt":f"A {material} spur on the bench.",
                                         "line":4,"minutes":6,"author":"New Field"})
        self.review(note["id"])
        entries=[row["entry"] for row in self.call("source-eligible")["eligible_entries"]]
        self.draft_edition(code="ED-EXTRA",ids=entries)
        self.grade("ED-EXTRA")
        self.activate("ED-EXTRA")

    def test_colloquial_name_opens_one_clue_covering_every_usable_specimen(self):
        result,followup=self.start()
        question=followup["next_question"]
        self.assertEqual(followup["state"],"open")
        self.assertEqual(followup["attempts_remaining"],2)
        self.assertEqual([match["serial"] for match in result["matches"]],["GEAR-MILL","GEAR-FAN"])
        self.assertCountEqual(question["options"],["iron","copper","unknown"])
        self.assertEqual(question["field"],"material")

    def test_correct_clue_identifies_still_usable_specimen_and_releases_citation(self):
        result,exchange=self.start()
        answer=self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"copper"})
        self.assertEqual(answer["state"],"resolved")
        self.assertEqual(answer["attempts_used"],1)
        self.assertEqual(answer["citation"]["serial"],"GEAR-FAN")
        self.assertEqual(answer["citation"]["line"],14)
        self.assertIn("copper teeth",answer["citation"]["excerpt"])

    def test_two_declined_clues_end_in_accession_lookup_without_citation(self):
        _result,exchange=self.start()
        first=self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"unknown"})
        self.assertEqual(first["state"],"open")
        second=self.call("clue-answer",{"question":first["next_question"]["question"],"choice":"unknown"})
        self.assertEqual(second["state"],"exhausted")
        self.assertEqual(second["attempts_used"],2)
        self.assertEqual(second["attempts_remaining"],0)
        self.assertIsNone(second["citation"])
        self.assertIn("accession number",second["note"])

    def test_retrying_the_same_answer_does_not_spend_a_second_attempt(self):
        _result,exchange=self.start()
        question=exchange["next_question"]["question"]
        first=self.call("clue-answer",{"question":question,"choice":"unknown"})
        replay=self.call("clue-answer",{"question":question,"choice":"unknown"})
        self.assertEqual(replay["attempts_used"],1)
        self.assertEqual(first["next_question"]["question"],replay["next_question"]["question"])
        with self.assertRaisesRegex(BusinessError,"already answered differently"):
            self.call("clue-answer",{"question":question,"choice":"iron"})

    def test_one_remaining_usable_specimen_cannot_answer_for_the_lecturer(self):
        result=self.query("spur")
        self.preserve("isolated",revision=1,serial="GEAR-FAN")
        exchange=self.call("clue-question",{"search":result["search"]},"viewer")
        self.assertEqual(exchange["state"],"exhausted")
        self.assertIsNone(exchange["next_question"])
        self.assertIsNone(exchange["citation"])
        self.assertEqual(exchange["attempts_used"],0)
        self.assertIn("accession number",exchange["note"])

    def test_unique_accession_never_opens_a_follow_up(self):
        exact=self.query("GEAR-FAN")
        self.assertIsNone(exact["followup"])
        cleared=self.call("clue-question",{"search":exact["search"]},"viewer")
        self.assertEqual(cleared["state"],"unambiguous")
        self.assertIsNone(cleared["next_question"])

    def test_custody_change_rebuilds_options_without_spending_an_answer(self):
        _result,exchange=self.start()
        first=self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"unknown"})
        second=first["next_question"]
        self.assertEqual(second["field"],"provenance")
        self.preserve("isolated",revision=1,serial="GEAR-FAN")
        self.preserve("display",revision=2,serial="GEAR-FAN")
        rebuilt=self.call("clue-answer",{"question":second["question"],"choice":"Pedal fan model"})
        self.assertEqual(rebuilt["outcome"],"refreshed")
        self.assertEqual(rebuilt["attempts_used"],1)
        self.assertEqual(rebuilt["attempts_remaining"],1)
        self.assertEqual(rebuilt["next_question"]["field"],"provenance")
        self.assertIn("without using an answer",rebuilt["note"])

    def test_second_clue_can_finish_an_identity_after_a_decline(self):
        _result,exchange=self.start()
        first=self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"unknown"})
        finish=self.call("clue-answer",{"question":first["next_question"]["question"],
                                        "choice":"Pedal fan model"})
        self.assertEqual(finish["state"],"resolved")
        self.assertEqual(finish["attempts_used"],2)
        self.assertEqual(finish["citation"]["serial"],"GEAR-FAN")

    def test_third_specimen_dropping_out_refreshes_options_without_a_charge(self):
        self.extra_spur("GEAR-PIN","brass")
        result,exchange=self.start()
        three=exchange["next_question"]
        self.assertEqual(three["field"],"material")
        self.assertCountEqual(three["options"],["copper","iron","brass","unknown"])
        self.preserve("isolated",revision=2,serial="GEAR-MILL")
        rebuilt=self.call("clue-question",{"search":result["search"]},"viewer")
        self.assertEqual(rebuilt["outcome"],"refreshed")
        self.assertEqual(rebuilt["attempts_used"],0)
        self.assertCountEqual(rebuilt["next_question"]["options"],["copper","brass","unknown"])
        self.assertIn("without using an answer",rebuilt["note"])

    def test_single_remaining_usable_specimen_needs_an_accession_lookup(self):
        result=self.query("spur")
        opened=self.call("clue-question",{"search":result["search"]},"viewer")
        self.assertEqual(opened["state"],"open")
        self.preserve("isolated",revision=2,serial="GEAR-MILL")
        resumed=self.call("clue-question",{"search":result["search"]},"viewer")
        self.assertEqual(resumed["state"],"exhausted")
        self.assertEqual(resumed["attempts_used"],0)
        self.assertIsNone(resumed["citation"])
        self.assertIn("accession number",resumed["note"])

    def test_old_receipt_cannot_release_a_citation_after_a_new_edition(self):
        result,exchange=self.start()
        self.draft_edition()
        self.grade()
        self.activate()
        answer=self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"copper"})
        self.assertEqual(answer["state"],"resolved")
        self.assertIsNone(answer["citation"])
        self.assertIn("no longer usable",answer["note"])

    def test_question_requires_the_receipt_it_belongs_to(self):
        _result,exchange=self.start()
        with self.assertRaisesRegex(BusinessError,"discovery receipt"):
            self.call("clue-question",{"search":999},"viewer")
        with self.assertRaisesRegex(BusinessError,"clue question"):
            self.call("clue-answer",{"question":999,"choice":"iron"})
        with self.assertRaisesRegex(BusinessError,"listed clue options"):
            self.call("clue-answer",{"question":exchange["next_question"]["question"],"choice":"timber"})
