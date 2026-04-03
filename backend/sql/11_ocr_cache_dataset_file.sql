-- Composite OCR cache: one row per (dataset_key, Google Drive file_id).
-- Changing dataset name → new dataset_key → cache miss → OCR re-runs.
-- Same dataset + same folder → same dataset_key → cache hits → skip download + OCR.

DROP INDEX IF EXISTS recipe_ocr_data_file_id_idx;

CREATE UNIQUE INDEX IF NOT EXISTS recipe_ocr_data_dataset_file_idx
    ON public.recipe_ocr_data (dataset_key, file_id)
    WHERE file_id IS NOT NULL AND trim(file_id) <> '';
