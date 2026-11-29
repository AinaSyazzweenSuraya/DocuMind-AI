# Requirements Document

## Introduction

DocuMind AI is a local-first intelligent document processing platform. It transforms unstructured documents (scanned PDFs, PDFs, and images) into structured, searchable, and actionable information using OCR, local LLM inference, deterministic validation, retrieval, and workflow automation.

Source of truth: "DocuMind_AI_Project_Blueprint.pdf" (the Blueprint). This document restates the Blueprint as testable requirements. Where the Blueprint is silent, ambiguous, or conflicting, the item is NOT silently resolved. It is recorded in the "Gaps, Conflicts, and Risks (Open Items)" section for a user decision. Open Items that the user has since decided are kept in that section and marked "Resolved".

Approved amendment of the Blueprint: pypdfium2 replaces PyMuPDF for PDF rendering (replacement approved; license verification is an Open spike, OI-48; see OI-29). Other approved decisions (lenient storage, mandatory tests, asynchronous processing, document statuses, upload limits) are stated in the requirements below as decided. Numeric defaults remain PROPOSED unless a requirement states that they are decided. The configurable settings listed in Requirement 24 are decided settings (name, environment-variable configurability, and listed default).

Project goals from the Blueprint:
- Local-first processing with free software and services.
- No paid AI APIs; target recurring cost of RM0.
- Full-stack portfolio project.
- Optional frontend deployment on Cloudflare free hosting with a local AI backend.

Pipeline (Blueprint order): Upload, Preprocess, OCR, Classification, LLM Structured Extraction, Deterministic Validation, Human Review (if needed), Store and Index, Search or RAG Chat, Optional Workflow Routing.

Delivery approach (Blueprint and user rules): incremental, one feature at a time, each with tests, one commit per feature. Modules (OCR, extraction, validation, retrieval, RAG) remain separate. No unnecessary frameworks or dependencies. Each phase is completed, tested, verified, and approved by the user at its checkpoint before any later-phase implementation task begins (Requirement 20.14). Technical spikes (OI-48 to OI-51) are documented under `docs/spikes` before the implementation decisions that depend on them are finalized (Requirement 20.16).

## Glossary

- **DocuMind_AI**: The complete system (frontend, backend, AI services, data stores).
- **Frontend**: The React + TypeScript + Tailwind CSS single-page application built with Vite.
- **Backend**: The FastAPI application served by Uvicorn that handles upload, orchestration, validation, storage, retrieval, and chat.
- **Upload_Service**: Backend component that accepts and stores original files.
- **Preprocessor**: Backend component that prepares page images using OpenCV and Pillow, and renders PDF pages using pypdfium2.
- **OCR_Engine**: Backend component that extracts text and, where supported, bounding boxes from page images using PaddleOCR.
- **Classifier**: Backend component that assigns a Document_Type using the Local_LLM.
- **Extractor**: Backend component that converts OCR text into schema-based JSON using the Local_LLM.
- **Validator**: Backend component of deterministic Python rules (required fields, dates, numerics, duplicates, totals).
- **Review_Center**: Frontend page and Backend endpoint set where users correct and verify uncertain or invalid extractions.
- **Indexer**: Backend component that chunks text, creates embeddings, and stores metadata and vectors.
- **Search_Service**: Backend component providing keyword (BM25), semantic, and hybrid search.
- **RAG_Service**: Backend component that retrieves chunks and generates grounded answers with citations.
- **Workflow_Agent**: Phase 7 component that routes documents by type, validation status, and processing needs, optionally using LangGraph.
- **Local_LLM**: A locally hosted instruction-tuned model (Blueprint example: Qwen, about 4B parameters, quantized) served by Ollama.
- **Ollama**: Local LLM runtime listening on port 11434.
- **Embedding_Model**: A Sentence Transformers model that runs locally (model not specified in the Blueprint; see Open Items).
- **Relational_Store**: SQLite database accessed through SQLAlchemy.
- **Vector_Store**: Qdrant instance (port 6333) holding the collection `documind_chunks`.
- **File_Store**: Local folders `data/uploads`, `data/processed`, `data/extracted`, and `data/evaluation`.
- **Document**: A single uploaded PDF, JPG, JPEG, or PNG file and its derived records.
- **Document_Type**: One of invoice, receipt, or contract (the Blueprint's named types), or the recorded value unclassified (handling of other documents is an Open Item).
- **Document_Status**: The value of documents.status, one of PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, or APPROVED (uppercase). PENDING means the Document is uploaded and processing has not started. PROCESSING means any stage is running or the Document is between stages (per-stage progress is held in processing_jobs). COMPLETED means all stages succeeded, all validation rules passed, indexing is done, and no review is needed. FAILED means a stage failed terminally because of a technical failure (documents.failed_stage and documents.last_error are set), including all OCR pages failing, a technical classification failure (Ollama unreachable, timeout, or invalid response after retries), an unavailable Vector_Store or Embedding_Model during indexing, retries exhausted, the 10-minute limit exceeded, or an interruption found at startup; a FAILED Document can be retried (Requirement 23). NEEDS_REVIEW means the Document awaits human review for a reason stored in documents.review_reason (low_confidence, unclassified, empty_text, extraction_invalid, or validation_failed); NEEDS_REVIEW is not an error status, and failed_stage and last_error are not set for it. APPROVED means a reviewer approved or corrected the Document and strict validation passed.
- **Processing_Job**: A background job record in the processing_jobs table that tracks the per-stage progress, status, and error of asynchronous work on one Document, and is identified by a job id.
- **Transition_Table**: The documented table of permitted Document_Status transitions defined in Requirement 14 and documented in `docs/architecture.md`.
- **Review_Reason**: The value of documents.review_reason, set whenever the Document status becomes NEEDS_REVIEW, one of low_confidence (classification Confidence_Score below CONFIDENCE_THRESHOLD), unclassified (Document_Type outside the supported set), empty_text (OCR text empty), extraction_invalid (extraction output unparseable or failing the Strict_Schema), or validation_failed (one or more validation rules failed). A Review_Reason is a reason for human review and is never an error.
- **Retry**: A user-requested resumption of a FAILED Document through POST /api/documents/{id}/retry, which resumes at documents.failed_stage without repeating earlier successful stages. A Retry is distinct from the automatic stage retries of Requirement 14.5.
- **OCR_Input_Image**: The per-page image produced by the full preprocessing sequence of Requirement 3.2 (including thresholding) and submitted to the OCR_Engine.
- **Display_Image**: The per-page readable image for human review, produced from the rendered page with contrast adjustment and deskewing only and without binarization (subject to the display-copy spike, OI-51).
- **Extraction_Schema**: A Pydantic model defining the fields for one Document_Type.
- **Strict_Schema**: The Extraction_Schema applied with full type and required-field validation. It is applied to corrected or approved JSON before an extraction is marked approved.
- **Lenient_Extraction**: The storage form of raw or partial Local_LLM output, where fields are nullable or str and invalid or incomplete values are preserved as returned, so that users can review and correct them.
- **Citation**: A reference to a source Document and page number that supports part of an answer.
- **Confidence_Score**: A numeric measure of certainty attached to a classification (used for escalation) or to an extracted field (informational only) (storage not defined in the Blueprint; see Open Items).
- **Cloudflare_Pages**: Free static hosting for the Frontend.
- **Cloudflare_Tunnel**: Optional outbound tunnel exposing the Backend without opening an inbound port.
- **Blueprint**: The source-of-truth PDF "DocuMind_AI_Project_Blueprint.pdf".

## Requirements

### Requirement 1: Document Upload and Storage

**User Story:** As a user, I want to upload PDF and image documents, so that DocuMind_AI can process them locally.

#### Acceptance Criteria

1. WHEN a user submits a file through POST /api/documents/upload, THE Upload_Service SHALL accept the file if its extension (compared case-insensitively) is one of pdf, jpg, jpeg, or png AND its detected content type is application/pdf, image/jpeg, or image/png respectively (content-type detection method is an Open Item, OI-42).
2. WHEN a file is accepted, THE Upload_Service SHALL store the original file in `data/uploads` and create a documents record containing id, original_filename, file_path, file_hash, mime_type, file_size (in bytes), status set to PENDING, uploaded_at, and updated_at, and SHALL return the created documents record to the caller within 5 seconds for files up to the maximum file size (5 seconds is a proposed default, pending Open Item OI-34).
3. IF a submitted file has an unsupported extension, an unsupported content type, or a content type that does not match its extension, THEN THE Upload_Service SHALL reject the upload, return an error message identifying the unsupported type and listing the supported formats (PDF, JPG, JPEG, PNG), and SHALL NOT store the file or create a documents record.
4. THE Upload_Service SHALL read the maximum file size from the environment variable MAX_UPLOAD_MB (default 25), and IF a submitted file exceeds that size, THEN THE Upload_Service SHALL reject the upload, return an error message stating the limit in megabytes, and SHALL NOT store the file or create a documents record (decided: default 25 MB, configurable; see OI-02).
5. WHEN a file is accepted, THE Upload_Service SHALL compute a file_hash of the file contents, using the same hash algorithm for every upload (algorithm is an Open Item, OI-42), and store the hash in the documents record.
6. IF the file_hash of a submitted file matches an existing documents record, THEN THE Upload_Service SHALL return the existing documents record to the user with an indication that the file is a duplicate, and SHALL NOT create a new documents record (duplicate scope and further behavior are an Open Item, OI-11).
7. IF a submitted file is empty (0 bytes) or the request contains no file, THEN THE Upload_Service SHALL reject the upload, return an error message indicating that a non-empty file is required, and SHALL NOT store the file or create a documents record.
8. IF storing the file or creating the documents record fails, THEN THE Upload_Service SHALL return an error message indicating the upload failed and SHALL NOT leave a stored file in `data/uploads` or a documents record for that upload.
9. THE Upload_Service SHALL read the maximum PDF page count from the environment variable MAX_PDF_PAGES (default 100), and IF a submitted PDF has more pages than that limit, THEN THE Upload_Service SHALL reject the upload, return an error message stating the page limit and the page count found, and SHALL NOT store the file or create a documents record (decided: default 100 pages, configurable; see OI-02).
10. IF a submitted PDF is encrypted (password-protected) or is corrupt so that its page count cannot be read, THEN THE Upload_Service SHALL reject the upload, return an error message naming the reason (encrypted or corrupt), and SHALL NOT store the file or create a documents record (the exact pypdfium2 error behavior for password-protected PDFs is Open until the spike OI-50 is recorded in `docs/spikes/pypdfium2-encrypted-pdf.md`; the implementation SHALL NOT assume unverified behavior).
11. THE DocuMind_AI SHALL list MAX_UPLOAD_MB and MAX_PDF_PAGES with their default values in `backend/.env.example` (Requirement 24).
12. IF the number of queued Processing_Jobs has reached MAX_QUEUED_JOBS, THEN THE Upload_Service SHALL reject the upload as defined in Requirement 23.7 and SHALL NOT store the file or create a documents record.

### Requirement 2: Document Listing, Retrieval, and Deletion

**User Story:** As a user, I want to list, view, and delete documents, so that I can manage my document library.

#### Acceptance Criteria

1. WHEN a user requests GET /api/documents, THE Backend SHALL return within 2 seconds the list of Documents, sorted by uploaded_at in descending order, each with id, original_filename, document_type, status, and uploaded_at (2 seconds is a proposed default, pending Open Item OI-34; pagination and filtering are an Open Item, OI-16).
2. IF no Documents exist when a user requests GET /api/documents, THEN THE Backend SHALL return an empty list.
3. WHEN a user requests GET /api/documents/{id} for an existing Document, THE Backend SHALL return within 2 seconds the Document metadata (including status, failed_stage, last_error, review_reason, escalated, and index_status) together with its Processing_Job records, OCR results, extraction record, validation results, and review record (2 seconds is a proposed default, pending Open Item OI-34).
4. IF a user requests GET /api/documents/{id} for an existing Document that has no OCR results, extraction record, validation results, or review record yet, THEN THE Backend SHALL return the Document metadata with each missing item set to null, or to an empty list for collection items.
5. IF a user requests GET /api/documents/{id} or DELETE /api/documents/{id} for a Document that does not exist, THEN THE Backend SHALL return an HTTP 404 response with an error message indicating the Document was not found, and SHALL NOT modify any stored data.
6. WHEN a user requests DELETE /api/documents/{id} for an existing Document whose status is not PROCESSING, THE Backend SHALL delete the original file, processed files, extracted files, relational records, document chunks, and Vector_Store points belonging to that Document, and SHALL return a success response within 30 seconds (30 seconds is a proposed default, pending Open Item OI-36; cascade and consistency approach is an Open Item, OI-12; deletion of a PROCESSING Document is governed by Requirement 23.5).
7. WHEN a deletion completes successfully, THE Backend SHALL return an HTTP 404 response for any subsequent GET /api/documents/{id} request for that Document, and SHALL omit that Document from GET /api/documents results.
8. IF any part of a deletion fails, THEN THE Backend SHALL return an error response naming each part that failed (original file, processed files, extracted files, relational records, document chunks, or Vector_Store points), SHALL keep the Document record with its existing data, and SHALL allow the user to repeat the DELETE request until it succeeds.

### Requirement 3: Page Preprocessing

**User Story:** As a user, I want page images cleaned before OCR, so that text recognition is more accurate on poor scans.

#### Acceptance Criteria

1. WHEN a PDF Document is processed, THE Preprocessor SHALL render each page to an image using pypdfium2 at 300 DPI, in page order, starting from page 1 (300 DPI is a proposed default, pending Open Item OI-35; pypdfium2 replaces PyMuPDF as an approved Blueprint amendment, see OI-29).
2. WHEN a page image is prepared for OCR, THE Preprocessor SHALL apply grayscale conversion, resizing, contrast adjustment, denoising, deskewing, and thresholding, in that order, using OpenCV and Pillow, where resizing scales the image down, preserving the aspect ratio, so that its longest side does not exceed OCR_MAX_SIDE_PX (default 2600; an image already within the cap is not enlarged) (order is a proposed default, pending Open Item OI-35; OCR_MAX_SIDE_PX is a decided setting, Requirement 24).
3. WHEN a page image has been preprocessed, THE Preprocessor SHALL store in `data/processed`, for each page, the OCR_Input_Image and the Display_Image, with the Document, page number, and variant (ocr or display) identifiable from each stored image name (production of a separate Display_Image is subject to the display-copy spike, OI-51; the default is to produce it).
4. IF a page cannot be rendered or preprocessed, THEN THE Preprocessor SHALL record the failing page number and an error description, mark that page as failed, retain the images already stored for other pages, and continue with the remaining pages.
5. IF all pages of a PDF Document fail rendering or preprocessing, THEN THE Preprocessor SHALL report the Document as failed with an error indicating that no page could be processed, and THE Backend SHALL set the Document status to FAILED with failed_stage set to preprocessing and last_error set to that error.
6. WHERE a PDF page contains an embedded text layer, THE Preprocessor SHALL follow the PDF text-layer handling decision recorded in the Open Items (Blueprint does not specify; see OI-22).
7. THE Preprocessor SHALL produce the Display_Image of a page from the rendered page image using contrast adjustment and deskewing only, with no thresholding or other binarization, so that the image is readable by a human reviewer.
8. WHEN a user requests GET /api/documents/{id}/pages/{page}/image, THE Backend SHALL return the Display_Image of that page, and WHEN the request includes the query parameter variant=ocr, THE Backend SHALL return the OCR_Input_Image of that page instead (the default variant is display; the value display is also accepted).
9. IF the Document does not exist, the page number is outside the pages of the Document, or the requested image was not produced (for example the page failed preprocessing), THEN THE Backend SHALL return an HTTP 404 response with an error message naming the missing item, and IF the variant value is not display or ocr, THEN THE Backend SHALL return a validation error identifying variant as invalid.
10. THE Backend SHALL keep the original uploaded file in `data/uploads` byte-for-byte unchanged by preprocessing, and THE Preprocessor SHALL write the OCR_Input_Image and the Display_Image only as separate files in `data/processed`.
11. THE project SHALL evaluate in a technical spike (OI-51) whether a separate Display_Image is needed, and SHALL record the final decision in `docs/spikes/display-copy.md`; until that decision is recorded the default is to produce the Display_Image, and this requirement SHALL be amended if the decision differs.

### Requirement 4: OCR Text Extraction

**User Story:** As a user, I want text extracted from scanned documents and images, so that the content becomes machine-readable.

#### Acceptance Criteria

1. WHEN a preprocessed page image is submitted, THE OCR_Engine SHALL extract the text from that page using PaddleOCR and complete processing within 30 seconds per page (30 seconds is a proposed default, pending Open Item OI-36; hard enforcement of the limit is an Open Item, OI-46).
2. WHERE PaddleOCR returns bounding boxes, THE OCR_Engine SHALL retain, for each recognized text region, the bounding box coordinates together with the text of that region (storage of bounding boxes is an Open Item, OI-07).
3. WHEN OCR completes for a page, THE OCR_Engine SHALL store one ocr_results record containing document_id, extracted_text, page_number (integer, 1 to MAX_PDF_PAGES), ocr_engine, processing_time (in milliseconds), and created_at (UTC timestamp) (MAX_PDF_PAGES defaults to 100; see Requirement 1.9).
4. IF OCR fails for a page or exceeds the 30-second per-page limit, THEN THE OCR_Engine SHALL mark that page as failed with an error indication of the failure reason, retain any ocr_results records already stored for other pages, and continue processing the remaining pages.
5. IF PaddleOCR detects no text on a page, THEN THE OCR_Engine SHALL store an ocr_results record for that page with an empty extracted_text and mark the page as completed with no text found.
6. WHEN OCR processing has finished for all pages of a Document, THE Backend SHALL keep the Document status as PROCESSING if at least one page succeeded (OCR finishing does not set COMPLETED, and the Document proceeds to the next stage), or SHALL set the Document status to FAILED with failed_stage set to ocr and last_error set to the failure reason if every page failed.
7. WHEN a user opens the DocumentDetails page for a Document, THE Frontend SHALL display the OCR result of each page in ascending page_number order, showing the page number and extracted text, SHALL display a failure indicator with the error reason for each failed page, and, for a Document whose status is FAILED, SHALL display failed_stage, last_error, and the Processing_Job status, and, for a Document whose status is NEEDS_REVIEW, SHALL display review_reason and the Processing_Job status.
8. WHEN a user requests the OCR trigger for an existing Document (endpoint path is an Open Item, OI-14), THE Backend SHALL start OCR as an asynchronous background job and SHALL return HTTP 202 with the Processing_Job id and the Document status, without waiting for OCR to finish.
9. IF a user requests the OCR trigger for a Document that does not exist, THEN THE Backend SHALL return an HTTP 404 response and SHALL create no Processing_Job; IF the Document status does not permit a transition to PROCESSING under the Transition_Table, THEN THE Backend SHALL return an HTTP 409 CONFLICT response and SHALL create no Processing_Job.

### Requirement 5: Document Classification

**User Story:** As a user, I want documents classified automatically, so that the correct extraction schema is applied.

#### Acceptance Criteria

1. WHEN OCR text is available for a Document, THE Classifier SHALL assign exactly one Document_Type from the set {invoice, receipt, contract} using the Local_LLM (handling of other document kinds is an Open Item, OI-10).
2. WHEN the Classifier assigns a Document_Type, THE Classifier SHALL produce a Confidence_Score as a decimal number from 0.00 to 1.00 inclusive (storage is an Open Item, OI-08).
3. WHEN the Classifier assigns a Document_Type, THE Backend SHALL store the Document_Type and the Confidence_Score in the documents record before the Document proceeds to extraction (storage location is a proposed default, pending Open Item OI-08).
4. IF the classification Confidence_Score is below CONFIDENCE_THRESHOLD (a decimal from 0.00 to 1.00, default 0.80; decided setting, Requirement 24), THEN THE Backend SHALL, through the single escalation decision function defined in Requirement 14.8, set the Document status to NEEDS_REVIEW with review_reason low_confidence, retain the assigned Document_Type and Confidence_Score in the documents record, and SHALL NOT set failed_stage or last_error (low confidence is a review reason, not an error).
5. IF the Local_LLM returns a well-formed classification result whose Document_Type is outside the set {invoice, receipt, contract}, THEN THE Classifier SHALL record the Document_Type as unclassified, THE Backend SHALL, through the escalation decision function of Requirement 14.8, set the Document status to NEEDS_REVIEW with review_reason unclassified and without setting failed_stage or last_error, and THE Backend SHALL NOT apply any extraction schema to the Document until a reviewer supplies a document_type override through POST /api/documents/{id}/extract (Requirement 6.11) or through the review request (Requirement 8.11) (the value "unclassified" is a proposed default, pending Open Item OI-10).
6. IF the Local_LLM is unreachable, returns an error, does not return a result within 60 seconds, or returns a response that cannot be parsed into a classification result (a technical classification failure), on every attempt allowed by Requirement 14.5, THEN THE Backend SHALL record the classification failure on the Processing_Job and set the Document status to FAILED with failed_stage set to classification and last_error describing the failure, so that the failure is visible to the Frontend by polling and is displayed with failed_stage, last_error, and the Processing_Job status, and the Document SHALL be eligible for Retry under Requirement 23.8 (60 seconds is a proposed default, pending Open Item OI-36).
7. IF the OCR text for a Document is empty, THEN THE Classifier SHALL record the Document_Type as unclassified and THE Backend SHALL, through the escalation decision function of Requirement 14.8, set the Document status to NEEDS_REVIEW with review_reason empty_text, without invoking the Local_LLM and without setting failed_stage or last_error.
8. WHILE classification is running, THE Backend SHALL keep the Document status as PROCESSING and run classification as a stage of an asynchronous Processing_Job.
9. THE Backend SHALL treat classification uncertainty (confidence below CONFIDENCE_THRESHOLD, a Document_Type outside the supported set, unclassified, or empty OCR text) as a review reason and SHALL NOT set the status FAILED, failed_stage, or last_error for it, and SHALL treat only technical classification failures (criterion 6) as errors.
10. WHEN classification ends with NEEDS_REVIEW under criterion 4, 5, or 7, THE Backend SHALL finish the classification Processing_Job without an error and SHALL record the review_reason in the audit log entry of the transition.

### Requirement 6: Structured Extraction

**User Story:** As a user, I want structured JSON extracted from document text, so that key data can be searched, validated, and reused.

#### Acceptance Criteria

1. WHEN a user requests POST /api/documents/{id}/extract for a Document whose effective Document_Type (the valid document_type override of criterion 11 when supplied, otherwise the stored Document_Type assigned by the Classifier) is invoice, receipt, or contract, THE Backend SHALL start extraction as an asynchronous background job and SHALL return HTTP 202 with the Processing_Job id and the Document status, and the Extractor SHALL prompt the Local_LLM to produce JSON for the Extraction_Schema of that Document_Type (classification status values are an Open Item, OI-05).
2. IF a user requests POST /api/documents/{id}/extract for a Document that does not exist, THEN THE Backend SHALL reject the request with an HTTP 404 error indicating the Document was not found and SHALL create no extraction_records record and no Processing_Job.
3. IF a user requests POST /api/documents/{id}/extract for a Document that is not classified or whose effective Document_Type is not invoice, receipt, or contract (for example unclassified without an override), THEN THE Backend SHALL reject the request with an error indicating the Document is not eligible for extraction and SHALL create no extraction_records record and no Processing_Job; IF the Document status does not permit a transition to PROCESSING under the Transition_Table, THEN THE Backend SHALL reject the request with an HTTP 409 CONFLICT response.
4. THE Backend SHALL define exactly one Pydantic Extraction_Schema (Strict_Schema) for each of invoice, receipt, and contract, together with a corresponding Lenient_Extraction model whose fields are nullable or str, so that raw or partial Local_LLM output can be stored without loss (field lists are an Open Item, OI-09; the receipt schema includes a document_number field).
5. WHEN the Local_LLM returns output that parses as a JSON object, THE Extractor SHALL store the output as a Lenient_Extraction, preserving invalid or incomplete values as returned, and SHALL evaluate the output against the Strict_Schema to determine whether it is strictly valid.
6. WHEN extraction output is stored, THE Backend SHALL store one extraction_records record containing document_id, document_type, extracted_json (the lenient output), extraction_model, extraction_status, any strict-validation error details, and created_at, where extraction_status is succeeded if the output is strictly valid, invalid if the output is stored leniently but fails the Strict_Schema, and failed if no JSON object could be parsed (status names are proposed defaults, pending Open Item OI-05).
7. IF the extraction_status is invalid or failed because the Local_LLM output is not a JSON object or fails the Strict_Schema, THEN THE Backend SHALL keep the stored Lenient_Extraction or raw output and the error details on the extraction_records record, SHALL, through the escalation decision function of Requirement 14.8, set the Document status to NEEDS_REVIEW with review_reason extraction_invalid, SHALL record the error details on the Processing_Job so that polling shows them, and SHALL NOT save a file in `data/extracted`.
8. IF the Ollama HTTP interface is unreachable or does not return a response within 120 seconds on every attempt allowed by Requirement 14.5, THEN THE Extractor SHALL store an extraction_records record with extraction_status set to failed and error details indicating the Local_LLM was unavailable or timed out, and THE Backend SHALL set the Document status to FAILED with failed_stage set to extraction and last_error set, so that the failure is visible on the Processing_Job and the extraction record by polling (120 seconds is a proposed default, pending Open Item OI-36).
9. WHEN extraction output is strictly valid, THE Extractor SHALL save a copy of the extracted JSON as a file in `data/extracted` and SHALL retain the extraction_records record if the file save fails, with the failure recorded on the Processing_Job and visible by polling.
10. THE Extractor SHALL perform extraction through the Ollama HTTP interface on port 11434 and SHALL NOT call any paid external AI API.
11. THE POST /api/documents/{id}/extract endpoint SHALL accept an optional request field document_type with a value from the set {invoice, receipt, contract} (the override), valid only WHEN the Document status is NEEDS_REVIEW.
12. IF the request supplies a document_type override and the Document status is not NEEDS_REVIEW, THEN THE Backend SHALL return an HTTP 409 CONFLICT response with a message naming the current status, and IF the override value is outside the set {invoice, receipt, contract}, THEN THE Backend SHALL return a validation error identifying document_type as invalid, and in both cases SHALL change no stored data and SHALL create no Processing_Job.
13. WHEN a valid document_type override is supplied for a Document in status NEEDS_REVIEW, THE Backend SHALL record the override in documents.document_type, SHALL write one audit log entry containing the Document identifier, the previous Document_Type, the new Document_Type, the source "reviewer override", and the timestamp, and SHALL then start extraction as an asynchronous Processing_Job with the status transition NEEDS_REVIEW to PROCESSING under Requirement 14.10, and the Extractor SHALL use the Extraction_Schema of the override type.
14. WHEN a Document moves from NEEDS_REVIEW to PROCESSING through the extract request, THE Backend SHALL clear documents.review_reason, and THE audit log entry of the transition SHALL retain the previous review_reason.

### Requirement 7: Deterministic Validation

**User Story:** As a user, I want extracted values checked by deterministic rules, so that missing, inconsistent, or suspicious values are detected.

#### Acceptance Criteria

1. WHEN a user requests POST /api/documents/{id}/validate for an existing Document, THE Validator SHALL run every validation rule defined for the Document's Document_Type, on the input JSON selected under criterion 10, using Python code and not the Local_LLM, and SHALL return the list of rule results to the caller within 5 seconds (5 seconds is a proposed default, pending Open Item OI-34).
2. IF the requested Document id does not exist, THEN THE Validator SHALL reject the request with an error indicating the Document was not found, SHALL NOT create any validation_results record, and SHALL leave all stored data unchanged.
3. THE Validator SHALL check each of the following against the Lenient_Extraction data (so that rules can fail on invalid or incomplete values instead of the data being rejected earlier): required fields present and non-empty, date validity (a real calendar date in a recognized format), numeric validity (a parseable number within 0.00 to 999,999,999.99 for monetary fields), duplicate documents, and total consistency (the sum of line item amounts plus tax equals the total) (required fields depend on Open Item OI-09; recognized date formats, monetary range, and total-consistency tolerance are proposed defaults, pending Open Item OI-41).
4. THE Validator SHALL treat a Document as a duplicate WHEN another Document of the same Document_Type that was uploaded earlier (ordered by uploaded_at, then id) has identical values for vendor, document number, and total amount (for invoice and receipt), or for party names and contract date (for contract), so that the duplicate result is deterministic and only the later Document is flagged (duplicate keys are proposed defaults, pending Open Items OI-11 and OI-41).
5. WHEN a validation rule completes, THE Validator SHALL store one validation_results record containing document_id, validation_rule, result (pass or fail), details, and created_at (UTC timestamp), with details limited to 1,000 characters (limit is a proposed default, pending Open Item OI-41).
6. IF any validation rule fails, THEN THE Backend SHALL, through the single escalation decision function defined in Requirement 14.8, set the Document status to NEEDS_REVIEW with review_reason validation_failed, and WHEN all rules pass, THE Validator SHALL NOT set NEEDS_REVIEW and SHALL leave COMPLETED to be set by the pipeline under Requirement 14.13 (when validation runs as part of a review save, Requirements 8.8 and 8.9 determine the status).
7. IF the Validator detects an arithmetic mismatch in totals, THEN THE Validator SHALL record the expected value, the found value, and the difference (found minus expected) in the details field, each rounded to 2 decimal places.
8. IF a validation rule cannot run because a required input value is missing or unparseable, THEN THE Validator SHALL record a fail result for that rule, SHALL continue running the remaining rules, and SHALL identify the affected field in details.
9. THE Backend SHALL perform all calculations, duplicate checks, and database writes in deterministic Python code, so that the same Document data produces identical rule results on every run.
10. WHEN POST /api/documents/{id}/validate runs, THE Validator SHALL validate the corrected_json of the latest review_records record whose corrected_json is non-null (latest by reviewed_at) when such a record exists, and otherwise SHALL validate the extracted_json of the current (latest by created_at) extraction_records record (precedence between an older review and a newer extraction is an Open Item, OI-53).
11. IF no review_records record with non-null corrected_json exists and no extraction_records record with non-null extracted_json exists for the Document, THEN THE Backend SHALL return an HTTP 409 CONFLICT response with the message "no extraction available", SHALL create no validation_results record, and SHALL leave all stored data unchanged.

### Requirement 8: Human Review and Correction

**User Story:** As a reviewer, I want to correct uncertain or invalid fields and save verified values, so that final data is trustworthy.

#### Acceptance Criteria

1. THE Frontend SHALL provide a Review_Center page listing every Document whose status is NEEDS_REVIEW, showing at most 50 Documents per page, ordered by upload time with the oldest first (page size is a proposed default, pending Open Item OI-16).
2. WHEN a reviewer opens a Document in the Review_Center, THE Frontend SHALL display the extracted fields, the validation failures, the review_reason, and the Display_Image of the source document page (fetched through `services/api.ts` per Requirement 12.9) side by side within 2 seconds (2 seconds is a proposed default, pending Open Item OI-34).
3. WHEN a reviewer submits POST /api/documents/{id}/review with a reviewer_status of "approved" or "corrected", THE Backend SHALL store a review_records record containing document_id, reviewer_status, corrected_json, any document_type override, any acknowledgements (Requirement 8.12), and reviewed_at (UTC timestamp), and return a success response (reviewer_status values are proposed defaults, pending Open Item OI-05; reviewer identity is an Open Item, OI-01).
4. WHEN a review is submitted, THE Backend SHALL validate the submitted corrected_json (or, for an "approved" review without corrected_json, the stored extracted_json) against the Strict_Schema of the effective Document_Type and re-run the Validator on that JSON before storing the review_records record.
5. IF the corrected or approved JSON fails strict schema validation, THEN THE Backend SHALL reject the review, return an error listing each failing field with its field name and the reason for failure, and store no review_records record and leave the Document status unchanged.
6. IF the Document identified by {id} does not exist, THEN THE Backend SHALL reject the request with a not-found error and store no review_records record.
7. IF reviewer_status is missing or is not "approved" or "corrected", THEN THE Backend SHALL reject the review with an error identifying reviewer_status as invalid and store no review_records record.
8. WHEN a review is saved, the corrected or approved JSON is strictly valid, and the re-run Validator reports zero validation failures other than failures acknowledged under Requirement 8.12, THE Backend SHALL set the Document status to APPROVED.
9. WHEN a review is saved and the re-run Validator reports one or more validation failures that are not acknowledged, THE Backend SHALL keep the Document status as NEEDS_REVIEW and return the remaining validation failures to the caller.
10. THE Backend SHALL keep the original extracted_json byte-for-byte unchanged after a review is saved (indexing uses OCR text only, so corrected values do not affect search; see Requirement 9.1 and OI-13).
11. WHERE a Document has Document_Type unclassified, THE Backend SHALL allow the reviewer to set a document_type override from the set {invoice, receipt, contract} in the review request together with corrected_json (the override before extraction, through POST /api/documents/{id}/extract under Requirement 6.11, is the preferred path), SHALL store the override in documents.document_type, SHALL apply the Strict_Schema and Validator rules of that Document_Type, and SHALL reject any override value outside that set with an error identifying document_type as invalid.
12. WHEN a reviewer submits an acknowledgement (a validation_rule name and a non-empty reason) for a failed non-data validation rule such as the duplicate rule, THE Backend SHALL record the acknowledgement and reason in the review_records record and SHALL exclude that failure from the failures that block approval, so that Documents are not stuck in NEEDS_REVIEW.
13. IF a reviewer submits an acknowledgement for a data validation rule (required fields, date validity, numeric validity, or total consistency) or without a reason, THEN THE Backend SHALL reject the review with an error identifying the acknowledgement as invalid and store no review_records record.
14. THE Backend SHALL accept POST /api/documents/{id}/review only WHEN the Document status is NEEDS_REVIEW, and IF the Document status is any other status, THEN THE Backend SHALL reject the request with an HTTP 409 CONFLICT response whose message names the current status, store no review_records record, and leave the Document unchanged.
15. WHILE a Document has status NEEDS_REVIEW and its review_reason is low_confidence, unclassified, or empty_text, THE Review_Center SHALL offer a document_type selection from the set {invoice, receipt, contract} and a control that submits POST /api/documents/{id}/extract with the selected document_type, and SHALL show the resulting Processing_Job progress by polling under Requirement 12.8.

### Requirement 9: Indexing

**User Story:** As a user, I want document text indexed, so that search and chat can find relevant content.

#### Acceptance Criteria

1. WHEN a Document has non-empty OCR text, THE Indexer SHALL split the OCR text (and only the OCR text; corrected or extracted values are not indexed) into chunks of 1 to CHUNK_MAX_CHARS characters each (default 500), where each chunk keeps the page_number of its source page and a chunk_index that starts at 0 and increases by 1 in reading order within the Document, and SHALL index the Document once OCR text exists, regardless of whether its status is NEEDS_REVIEW (CHUNK_MAX_CHARS is a decided setting that replaces the former hard-coded 1,000-character maximum (default changed from 1000 to 500 by D-CHUNK-500), Requirement 24; overlap and splitting boundaries remain open under OI-37; decided: see OI-13).
2. IF a Document has empty OCR text, THEN THE Indexer SHALL create zero chunks, record an indexing failure indicating that no text is available, set index_status to failed, and leave the Document retrievable through relational queries.
3. WHEN chunks are created, THE Indexer SHALL first persist them in the Relational_Store, storing one document_chunks record per chunk containing document_id, page_number, chunk_text, chunk_index, and created_at, together with the corresponding SQLite FTS rows, in a single transaction, before any embedding is generated or any vector is written to the Vector_Store.
4. WHEN the document_chunks records and FTS rows have been committed, THE Indexer SHALL generate one embedding per chunk with the Embedding_Model running locally, without sending chunk text to any external service (model is an Open Item, OI-19; model input length versus chunk size is an Open Item, OI-45).
5. WHEN embeddings are generated, THE Indexer SHALL replace the vectors of the Document in the Qdrant collection `documind_chunks` by deleting all points whose payload document_id equals the Document id and then upserting one point per chunk with payload document_id, page_number, chunk_index, document_type, and chunk_text.
6. IF the Vector_Store is unavailable or rejects a write, THEN THE Indexer SHALL record an indexing failure indicating the Vector_Store error, retain the document_chunks records and FTS rows already stored in the Relational_Store, set index_status to failed, set failed_stage to indexing and last_error to the error, set the Document status to FAILED once the retries of Requirement 14.5 are exhausted, and keep the Document retrievable through relational queries.
7. IF the Embedding_Model fails to generate an embedding for any chunk, THEN THE Indexer SHALL record an indexing failure indicating the embedding error, retain the document_chunks records and FTS rows already stored in the Relational_Store, write no vectors for that attempt to the Vector_Store, set index_status to failed, set failed_stage to indexing and last_error to the error, set the Document status to FAILED once the retries of Requirement 14.5 are exhausted, and keep the Document retrievable through relational queries.
8. WHEN a Document is re-indexed, THE Indexer SHALL replace the previous document_chunks records and FTS rows with the new ones atomically in a single SQLite transaction, and SHALL then replace the Vector_Store vectors by delete and upsert filtered by document_id (criterion 5), so that no chunk or vector from the previous indexing remains after success.
9. IF re-indexing fails before the SQLite transaction of criterion 8 commits, THEN THE Indexer SHALL roll the transaction back, record an indexing failure, and keep the previous chunks, FTS rows, and vectors of that Document unchanged; IF the SQLite transaction committed but the vector write fails, THEN THE Indexer SHALL set index_status to failed and record the failure under criterion 6 or 7, and the indexing Retry of criterion 11 SHALL reconcile the vectors with the stored chunks.
10. THE Backend SHALL store an index_status field on the documents record with a value of not_indexed, indexed, or failed (value names are proposed defaults, pending Open Item OI-05), and SHALL set index_status to indexed only after the vectors of the Document have been upserted successfully.
11. WHEN a Retry is requested for a Document with failed_stage indexing (Requirement 23.12), THE Indexer SHALL reuse the document_chunks records already stored (and SHALL create chunks from the stored OCR text only if none are stored), SHALL re-embed the chunks and upsert the vectors under criteria 4 and 5, and SHALL NOT repeat OCR, classification, or extraction.

### Requirement 10: Search

**User Story:** As a user, I want keyword, semantic, and hybrid search, so that I can find documents by exact terms or by meaning.

#### Acceptance Criteria

1. WHEN a user submits POST /api/search with a query of 1 to 1,000 characters and mode keyword, THE Search_Service SHALL return up to 10 chunks, taken from the document_chunks and FTS rows in the Relational_Store regardless of Vector_Store availability or index_status, ranked by descending BM25 score (SQLite FTS5 bm25 values are negative with lower being better, and SHALL be converted to higher-is-better before ranking) within 2 seconds (query limit, result count, and latency are proposed defaults, pending Open Items OI-37 and OI-34; BM25 library is an Open Item, OI-20).
2. WHEN a user submits POST /api/search with a query of 1 to 1,000 characters and mode semantic, THE Search_Service SHALL return up to 10 chunks ranked by descending vector similarity score from the Vector_Store, with cosine similarity s rescaled as (s+1)/2 to the range 0 to 1, within 3 seconds (3 seconds is a proposed default, pending Open Item OI-34).
3. WHEN a user submits POST /api/search with a query of 1 to 1,000 characters and mode hybrid, THE Search_Service SHALL return up to 10 chunks ranked by descending combined score, calculated as 0.5 times the normalized keyword score plus 0.5 times the normalized semantic score, within 3 seconds, where the semantic score is cosine similarity rescaled as (s+1)/2 to the range 0 to 1, the keyword score is the FTS5 bm25 value converted from negative lower-is-better to higher-is-better and min-max normalized over the candidate set, the candidate set is the top 50 results of each retriever, and a chunk absent from one retriever receives 0 for that component (scoring method and 0.5/0.5 weights are proposed defaults, pending Open Item OI-25).
4. THE Search_Service SHALL return, for each result, the document_id, page_number (integer of 1 or greater), chunk_index (integer of 0 or greater), chunk_text, and score (number).
5. IF a search query is empty or contains only whitespace characters, THEN THE Search_Service SHALL reject the request with a validation error indicating that the query is required, and SHALL return no results.
6. IF a search query exceeds 1,000 characters, or the mode is missing or is not one of keyword, semantic, or hybrid, THEN THE Search_Service SHALL reject the request with a validation error indicating the invalid field, and SHALL return no results.
7. WHEN a search matches no chunks, THE Search_Service SHALL return a successful response containing an empty result list.
8. IF the Vector_Store is unavailable or does not respond within 5 seconds during a semantic or hybrid search, THEN THE Search_Service SHALL return an error indicating that search is temporarily unavailable, and SHALL return no partial results (5 seconds is a proposed default, pending Open Item OI-36).
9. THE Search_Service SHALL escape or quote the user query before passing it to the keyword retriever, so that special characters (for example quotes, asterisks, parentheses, colons, and hyphens) never raise a query syntax error.
10. THE project SHALL include explicit automated tests for the empty-result behavior of criterion 7, the Vector_Store failure behavior of criterion 8, the special-character query handling of criterion 9, and the keyword-search behavior of criterion 11.
11. WHILE the Vector_Store is unavailable or a Document has index_status failed, THE Search_Service SHALL still serve keyword searches over the SQLite chunks of that Document, and keyword search SHALL NOT depend on vectors or on the Embedding_Model.
12. WHEN a semantic or hybrid search runs, THE Search_Service SHALL exclude vector results of Documents whose index_status is failed (their stored vectors may not match the current chunks), and for hybrid search SHALL still include the keyword results of those Documents (exclusion rule is a proposed default, pending Open Item OI-54).

### Requirement 11: Grounded Question Answering (RAG)

**User Story:** As a user, I want to ask questions about my documents and get answers with sources, so that I can verify every answer.

#### Acceptance Criteria

1. WHEN a user submits POST /api/chat with a question of 1 to 2,000 characters, THE RAG_Service SHALL retrieve up to 5 chunks ranked by relevance from the user's own Documents, generate an answer with the Local_LLM using only the retrieved chunks as context, and return the answer synchronously within CHAT_TIMEOUT_S seconds (default 60, configurable) (limits are proposed defaults, pending Open Items OI-37 and OI-36; document ownership depends on Open Item OI-01).
2. IF a POST /api/chat question is empty, contains only whitespace, or exceeds 2,000 characters, THEN THE RAG_Service SHALL reject the request with a validation error indicating the question length limits, and SHALL NOT call the Local_LLM.
3. WHEN THE RAG_Service returns an answer, THE RAG_Service SHALL include in the response 1 to 5 Citations, each containing document_id, original_filename, and page_number, and each Citation SHALL refer to a retrieved chunk used as context for that answer by the chunk's 1-based context number, with Citations deduplicated by (document_id, page_number).
4. IF no chunks are retrieved, or none of the retrieved chunks contains information needed to answer the question, THEN THE RAG_Service SHALL return an answer stating that the documents do not contain the answer, SHALL return an empty Citations list, and SHALL NOT present information that is not in the retrieved chunks.
5. IF the Local_LLM is unreachable or does not respond within CHAT_TIMEOUT_S seconds (default 60), THEN THE RAG_Service SHALL return an error response indicating that the answer could not be generated, SHALL return no partial answer, and SHALL keep the previously stored conversation unchanged (conversation storage is an Open Item, OI-06; chat runs synchronously initially, a background design is not required).
6. THE Frontend SHALL provide a Chat page that displays the conversation in chronological order, with each user question and each answer shown as a separate message, and lists the Citations below each answer.
7. WHEN a user selects a Citation, THE Frontend SHALL navigate to the Document page of the cited document_id and display the cited page_number.
8. THE RAG_Service SHALL use the Local_LLM served by Ollama and SHALL NOT call any paid external AI API.

### Requirement 12: Dashboard and Frontend Pages

**User Story:** As a user, I want a clear web interface, so that I can operate the whole pipeline without command-line tools.

#### Acceptance Criteria

1. THE Frontend SHALL provide the pages Dashboard, Documents, DocumentDetails, ReviewCenter, and Chat, each reachable from a navigation element visible on every page, except DocumentDetails, which is reachable by selecting a Document in the Documents page or the ReviewCenter page.
2. THE Frontend SHALL send every Backend request through the single API service module (`services/api.ts`), with zero direct Backend calls from page or component code, and SHALL NOT use XMLHttpRequest, EventSource, or an img src attribute to call the Backend for authenticated data outside `services/api.ts`.
3. THE Frontend SHALL be written in TypeScript with Tailwind CSS styling and Lucide React icons.
4. WHEN the Dashboard loads, THE Frontend SHALL display the count of Documents for each Document_Status (PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED), the count of Documents for each Document_Type, and the number of Documents awaiting review, with a count of 0 shown for any status or Document_Type that has no Documents.
5. IF a Backend request fails or does not respond within the request timeout, THEN THE Frontend SHALL display an error message indicating that the request failed, keep the data already displayed on the page unchanged, and provide a control to retry the request (the default timeout is 30 seconds and is configurable, and a per-call override applies to the chat request; 30 seconds is a proposed default, pending Open Item OI-36).
6. WHILE a Backend request is in progress, THE Frontend SHALL display a loading indicator in the affected page area and remove the indicator within 500 milliseconds after the request succeeds or fails (500 milliseconds is a proposed default, pending Open Item OI-34).
7. WHEN the Dashboard loads and the Backend returns no Documents, THE Frontend SHALL display all counts as 0 and a message indicating that no Documents exist.
8. WHILE a Document status is PENDING or PROCESSING, THE Frontend SHALL poll GET /api/documents/{id} at the interval set by POLL_INTERVAL_MS, read in the Frontend as VITE_POLL_INTERVAL_MS (default 2000 milliseconds, that is 2 seconds; decided setting, Requirement 24), and update the displayed status and Processing_Job progress, and SHALL stop polling when the status becomes COMPLETED, FAILED, NEEDS_REVIEW, or APPROVED or when the user leaves the page.
9. WHEN the Frontend displays a page image, THE Frontend SHALL fetch the Display_Image from GET /api/documents/{id}/pages/{page}/image as a blob through `services/api.ts` and display the resulting object URL, and SHALL NOT use the Backend URL as an img src attribute.
10. WHILE a Document has status FAILED, THE Frontend SHALL display failed_stage and last_error and a Retry control that calls POST /api/documents/{id}/retry through `services/api.ts` and resumes status polling under criterion 8 on success.
11. WHILE a Document has status NEEDS_REVIEW, THE Frontend SHALL display its review_reason as a review reason and not as an error.

### Requirement 13: Health and System Status

**User Story:** As a developer, I want a health endpoint, so that I can confirm that all local services are available.

#### Acceptance Criteria

1. WHEN a client requests GET /api/health, THE Backend SHALL return, within 5 seconds, a status of "available" or "unavailable" for each of the Backend, the Relational_Store, Ollama, and the Vector_Store (5 seconds is a proposed default, pending Open Item OI-36).
2. WHEN a client requests GET /api/health and all four services report "available", THE Backend SHALL return an overall status of "healthy".
3. THE Backend SHALL run the probes of the dependent services (the Relational_Store, Ollama, and the Vector_Store) concurrently, and IF one or more of them are unreachable or do not respond within 2 seconds of the Backend's check, THEN THE Backend SHALL report each such service as "unavailable", report the overall status as "degraded", and still return a response to the client within 5 seconds (2 seconds is a proposed default, pending Open Item OI-36).
4. IF a health check of one dependent service fails, THEN THE Backend SHALL still report the status of every other service, and SHALL NOT modify or lose any stored data as a result of the check.

### Requirement 14: Workflow Routing and Agent (Phase 7)

**User Story:** As a user, I want documents routed automatically by type, validation status, and processing needs, so that routine documents need no manual steps.

#### Acceptance Criteria

1. WHEN a Document finishes a pipeline stage, THE Workflow_Agent SHALL select the next stage within 2 seconds, using the Document_Type, the validation status (passed or failed), and the processing needs (OCR, extraction, validation, or indexing still pending) of that Document, and SHALL run indexing as soon as OCR text exists, independent of validation or review outcome (2 seconds is a proposed default, pending Open Item OI-36).
2. WHEN the Workflow_Agent or the pipeline changes the Document_Status of a Document, THE Backend SHALL write one audit log entry containing the Document identifier, the previous state, the new state, and the timestamp of the transition (storage design is an Open Item, OI-06).
3. IF a Document fails validation, THEN THE Workflow_Agent SHALL, through the escalation decision function of criterion 8, set the Document status to NEEDS_REVIEW with review_reason validation_failed, set the boolean documents.escalated to true, and add the Document to the Review_Center queue within 5 seconds, and SHALL retain all data extracted so far (the 5 seconds is a proposed default, pending Open Item OI-36).
4. IF the classification Confidence_Score of a Document is below CONFIDENCE_THRESHOLD (default 0.80, range 0.00 to 1.00; decided setting, Requirement 24; see OI-23), THEN THE Workflow_Agent SHALL, through the escalation decision function of criterion 8, set the Document status to NEEDS_REVIEW with review_reason low_confidence, set the boolean documents.escalated to true, and add the Document to the Review_Center queue within 5 seconds, and SHALL retain all data extracted so far (per-field Confidence_Scores are informational and do not trigger escalation).
5. IF a pipeline stage module returns a technical error (including an unreachable service or an invalid response) or exceeds its stage timeout, THEN THE Workflow_Agent SHALL retry the stage automatically up to 3 times (uncertainty results that lead to NEEDS_REVIEW are not errors and are not retried), and if all retries fail, THE Workflow_Agent SHALL set the Document status to FAILED with failed_stage and last_error, retain the data from completed stages, and record the failure in the audit log, where the stage timeouts are OCR 30 seconds per page, classification 60 seconds, extraction 120 seconds, and indexing configurable, and the overall budget is 10 minutes per Document (values are proposed defaults, pending Open Item OI-36).
6. WHERE LangGraph is adopted for orchestration, THE Workflow_Agent SHALL implement conditional processing as a LangGraph graph (necessity of orchestration libraries is an Open Item, OI-28).
7. THE Workflow_Agent SHALL call the existing OCR, extraction, validation, and indexing modules and SHALL NOT duplicate their logic.
8. THE Backend SHALL make every escalation decision (whether a Document moves to NEEDS_REVIEW because of classification confidence, unclassified type, empty OCR text, extraction invalidity, or validation failure) in one decision function owned by the pipeline and Workflow_Agent, and the Classifier, Extractor, and Validator SHALL report their results to that function and SHALL NOT set the status themselves.
9. WHEN the escalation decision function moves a Document to NEEDS_REVIEW, THE Backend SHALL set documents.review_reason to exactly one of: low_confidence (classification Confidence_Score below CONFIDENCE_THRESHOLD), unclassified (Document_Type outside {invoice, receipt, contract}), empty_text (OCR text empty), extraction_invalid (extraction output unparseable or failing the Strict_Schema), or validation_failed (at least one validation rule failed), SHALL set documents.escalated to true, and SHALL NOT set failed_stage or last_error; technical failures are not escalation decisions and result in FAILED under criterion 5.
10. THE Backend SHALL change Document_Status only through a Transition_Table that permits exactly these transitions: PENDING to PROCESSING (a job starts); PROCESSING to COMPLETED, FAILED, or NEEDS_REVIEW (a stage sequence ends, with the escalation decision function choosing NEEDS_REVIEW and its review_reason); NEEDS_REVIEW to APPROVED (a valid review), PROCESSING (an extract request with or without document_type override, or an OCR trigger), or FAILED; FAILED to PROCESSING (Retry under Requirement 23.8, or an OCR or extract trigger); COMPLETED to PROCESSING or NEEDS_REVIEW; and APPROVED to PROCESSING.
11. WHEN a Document moves from FAILED to PROCESSING, THE Backend SHALL clear failed_stage and last_error, and WHEN a Document moves from NEEDS_REVIEW to PROCESSING, THE Backend SHALL clear review_reason, and in both cases THE audit log entry of the transition SHALL retain the cleared values; THE Backend SHALL retain review_reason when a Document moves from NEEDS_REVIEW to APPROVED.
12. IF a requested Document_Status change is not permitted by the Transition_Table, THEN THE Backend SHALL reject the change, leave the Document_Status unchanged, and write a log entry containing the Document identifier, the current status, and the rejected target status; THE DocuMind_AI SHALL document the Transition_Table in `docs/architecture.md`.
13. WHEN all pipeline stages for a Document have succeeded, all validation rules have passed, indexing is done, and no review is needed, THE Backend SHALL set the Document status to COMPLETED.
14. THE Backend SHALL remove the former status values ocr_failed, reviewed, indexed, and escalated from the set of Document_Status values, SHALL represent escalation only as the boolean documents.escalated, SHALL record the failed stage in documents.failed_stage and the error in documents.last_error whenever the status is FAILED, and SHALL record documents.review_reason whenever the status is NEEDS_REVIEW.
15. WHEN the Backend writes an audit log entry for a transition into NEEDS_REVIEW, THE entry SHALL also contain the review_reason, and WHEN the Backend writes an audit log entry for a transition into FAILED, THE entry SHALL also contain the failed_stage.

### Requirement 15: Deployment and Remote Access (Phase 8)

**User Story:** As a developer, I want to run the stack locally and optionally publish the frontend, so that I can demonstrate the project at no recurring cost.

#### Acceptance Criteria

1. THE DocuMind_AI SHALL provide a Docker Compose configuration in `deployment/docker-compose.yml` that starts the Backend and Qdrant with a single `docker compose up` command run from the `deployment` directory, where Qdrant MAY instead run in local embedded mode (decided: Ollama runs natively on the host by default; see OI-40, OI-26, and OI-27).
2. WHEN the `docker compose up` command is run on a machine with Docker installed and the required images available, THE DocuMind_AI SHALL report each service that Compose starts (the Backend and Qdrant, and Ollama when the optional profile of criterion 10 is enabled) as running within 120 seconds (120 seconds is a proposed default, pending Open Item OI-36).
3. IF a service defined in `deployment/docker-compose.yml` fails to start, THEN THE DocuMind_AI SHALL leave the other services running, and Docker Compose SHALL report the failed service name and a non-zero exit status for that service.
4. WHERE Cloudflare_Pages is used, THE Frontend SHALL be built as a static site containing no server-side runtime, and THE Frontend build output SHALL be deployed to Cloudflare_Pages.
5. WHERE Cloudflare_Tunnel is used (opt-in, not the default; see Requirement 18.3), THE Backend SHALL be reachable through the tunnel with no inbound port opened on the host firewall or router (see Open Items OI-03 and OI-44).
6. WHERE the environment variable API_AUTH_TOKEN is configured, THE Backend SHALL require authentication on all `/api` endpoints except `GET /api/health`, regardless of the client address and without loopback detection (authentication design is an Open Item, OI-01 and OI-30).
7. IF API_AUTH_TOKEN is configured and a request to an `/api` endpoint other than `GET /api/health` arrives without valid credentials, THEN THE Backend SHALL reject the request, perform no operation, and return an error response indicating authentication is required (authentication design is an Open Item, OI-01).
8. THE DocuMind_AI SHALL bind Ollama (port 11434) and Qdrant (port 6333) only to the loopback interface (127.0.0.1) or the local Docker network, so that a connection attempt to either port from another host on the LAN or the internet is refused or times out.
9. WHERE a Cloudflare Worker is used, THE Worker SHALL only forward requests to the Backend and return its responses, and THE Worker SHALL NOT run OCR or LLM workloads.
10. WHERE the optional Compose profile for containerized Ollama is enabled, THE `deployment/docker-compose.yml` SHALL start Ollama as an additional service, and WHEN the profile is not enabled, THE Backend SHALL use the Ollama instance running natively on the host.
11. IF the environment variable REMOTE_MODE (default false; decided setting, Requirement 24) is set to true and API_AUTH_TOKEN is missing or empty, THEN THE Backend SHALL refuse to start and show an error message naming API_AUTH_TOKEN.
12. WHERE Docker is available on the machine, THE project SHALL provide a local smoke test of the Docker and Compose configuration that runs `docker compose up` from the `deployment` directory, verifies that the Backend health endpoint GET /api/health reports a response, and verifies loopback-only binding of Qdrant (port 6333) and, where containerized, Ollama (port 11434) by a connection attempt from a non-loopback address of the host that is refused or times out, and SHALL run this test only when explicitly selected through the `live` test marker or a documented script.
13. THE project SHALL record the date, environment, commands, and results of each Docker smoke run in `docs/spikes/docker-smoke.md`, and WHERE Docker is unavailable, THE project SHALL document in the same file the manual verification steps and the results of performing them, without using skip, skipif, xfail, or importorskip (Requirement 20.11).
14. THE Cloudflare Worker SHALL remain optional, and THE DocuMind_AI SHALL NOT require the Worker, Cloudflare_Pages, or Cloudflare_Tunnel for any core local function (upload, processing, review, search, chat, and health).

### Requirement 16: Evaluation and Documentation (Phase 8)

**User Story:** As a developer, I want measured quality and clear documentation, so that the project is credible as a portfolio piece.

#### Acceptance Criteria

1. WHEN the evaluation procedure is invoked, THE DocuMind_AI SHALL compute OCR accuracy as character error rate and word error rate (each reported as an unclamped value of 0.0 or greater, which may exceed 1.0), and extraction accuracy as per-field precision, recall, and F1 score (each reported as a value from 0.0 to 1.0), by comparing system output against ground-truth labels for every document stored in `data/evaluation` (metrics, dataset, and ground-truth format are an Open Item, OI-32; evaluation data privacy is an Open Item, OI-04).
2. WHEN the evaluation procedure completes, THE DocuMind_AI SHALL write a report to `docs/evaluation.md` containing the OCR metrics, the extraction metrics, the number of documents evaluated, and the date and time of the run, overwriting any previous report at that path.
3. IF `data/evaluation` does not exist, contains zero documents, or contains a document without a ground-truth label, THEN THE DocuMind_AI SHALL abort the evaluation procedure with an error message identifying the missing directory, or the unlabeled document names, and SHALL leave any existing `docs/evaluation.md` unchanged.
4. THE DocuMind_AI SHALL provide README.md, docs/architecture.md, docs/api.md, docs/database.md, and docs/evaluation.md, each as a non-empty file.
5. THE DocuMind_AI SHALL provide a README.md that contains sections for project description, prerequisites, installation steps, run instructions, and a link to each file under `docs/`, and that documents the opt-in Cloudflare Tunnel exception of Requirement 18.3.
6. THE DocuMind_AI SHALL provide a LICENSE file containing the full text of the MIT license unless the user changes the choice (decided: permissive license, MIT by default; see OI-39).
7. THE DocuMind_AI SHALL provide a .gitignore file with entries that cause Git to ignore the `data` directory, model files, and secret files (including `.env` files), such that `git check-ignore` reports each of these as ignored (see Open Item OI-33).
8. THE DocuMind_AI SHALL provide `docs/licenses.md` recording, for each important dependency (including pypdfium2, whose license is Open until the licensing spike OI-48 records its verified result in `docs/spikes/pypdfium2-license.md` and here, and which SHALL NOT be assumed permissive before then), the name, version, license identifier, license URL, and its compatibility with the LICENSE file and with publication in a public GitHub repository.

## Non-Functional Requirements

### Requirement 17: Cost and Licensing

**User Story:** As the project owner, I want zero recurring cost and verified licenses, so that the project stays free and legally sound.

#### Acceptance Criteria

1. THE DocuMind_AI SHALL operate with a recurring cost of 0.00 USD per month for AI inference, vector database hosting, and backend hosting, with no payment method required to activate or keep any component running.
2. THE DocuMind_AI SHALL use only components whose license or free tier permits the project's intended use, which is non-commercial personal portfolio use, with up to 100 documents and up to 10 concurrent users, without payment (use case and sizing values are proposed assumptions, pending Open Item OI-38).
3. WHEN a model, library, or service is selected, THE project documentation (`docs/licenses.md`) SHALL record its name, version, license identifier, license URL, and the free-tier limits (request quota, storage quota, and rate limit) before the component is merged into the project, and SHALL state its compatibility with publication in a public GitHub repository.
4. IF a selected component has no free option for the intended use, or its free-tier quota is lower than the intended usage in criterion 2, THEN THE project documentation SHALL record the component as rejected, and THE DocuMind_AI SHALL NOT include it in the delivered system.
5. WHERE a hosted quota-limited service is used, IF its free-tier quota is exhausted during operation, THEN THE DocuMind_AI SHALL reject the affected request with an error message indicating the quota is exhausted, SHALL NOT incur any charge, and SHALL preserve all previously stored documents and data (this criterion does not apply when no hosted quota-limited service is used).
6. WHERE a permissive-licensed alternative exists, THE DocuMind_AI SHALL NOT depend on a component under the AGPL license.

### Requirement 18: Local-First Privacy

**User Story:** As a user, I want my documents processed on my own machine, so that sensitive content stays private.

#### Acceptance Criteria

1. WHEN a document is submitted for processing, THE DocuMind_AI SHALL perform OCR, classification, extraction, embedding, retrieval, and generation on the local machine without sending document content, extracted text, embeddings, or queries to any host outside the local machine (the opt-in exception of criterion 3 applies only to access through Cloudflare).
2. THE DocuMind_AI SHALL store original files, derived data, and vectors only on the local machine's storage.
3. WHILE DocuMind_AI is processing documents or answering queries, THE DocuMind_AI SHALL open zero outbound network connections to non-loopback addresses that carry document content, extracted text, embeddings, or user queries, with one opt-in exception: WHERE Cloudflare_Tunnel or Cloudflare_Pages is enabled by the user, API traffic carrying document content transits the Cloudflare network, and the README SHALL document this exception, and the exception is not enabled by default.
4. IF a local processing component (OCR, classification, extraction, embedding, retrieval, or generation) is unavailable or fails, THEN THE DocuMind_AI SHALL stop processing the affected document, show an error message identifying the failed component, and SHALL NOT fall back to any remote service. Data already stored locally SHALL be preserved. For a Document with status FAILED, THE Frontend SHALL show failed_stage, last_error, and the Processing_Job status, and for a Document with status NEEDS_REVIEW, THE Frontend SHALL show review_reason and the Processing_Job status.
5. THE DocuMind_AI SHALL load secrets and configuration from environment variables, and SHALL list every Backend variable it reads, with a placeholder value (or, for the settings of Requirement 24, the default value) and no real secret, in `backend/.env.example`, and every Frontend VITE_* variable in `frontend/.env.example`, with no `.env.example` file at the repository root.
6. THE DocuMind_AI SHALL keep secrets out of source control, such that no file tracked in the repository contains a real secret value and the file containing real secret values is excluded from version control.
7. IF a required environment variable is missing or empty at startup, THEN THE DocuMind_AI SHALL refuse to start, show an error message naming the missing variable, and SHALL NOT substitute a default secret value.
8. THE DocuMind_AI SHALL download models only during setup (one-time downloads; see OI-17), and WHILE running at runtime, THE DocuMind_AI SHALL disable telemetry and update checks, including HF_HUB_OFFLINE and HF_HUB_DISABLE_TELEMETRY for Hugging Face libraries, Qdrant telemetry, and the PaddleOCR model-source connectivity check (the exact opt-out setting for the pinned PaddleOCR version is Open until the spike OI-49 records it in `docs/spikes/paddleocr-connectivity.md`).

### Requirement 19: Modularity and Maintainability

**User Story:** As a developer, I want modular components, so that each stage can be changed or tested independently.

#### Acceptance Criteria

1. THE Backend SHALL implement each of the eight pipeline stages (OCR, classification, extraction, validation, embeddings, retrieval, RAG, and agents) as its own separate module under `backend/app/services/ai`, with no stage defined inside another stage's module.
2. THE Backend SHALL expose each of the eight pipeline stages through an interface, so that a test can replace any single stage with a fake implementation without modifying the code of any other stage.
3. WHEN a test replaces one pipeline stage with a fake implementation, THE Backend SHALL run the remaining seven stages unchanged and use the fake implementation's output as that stage's output.
4. THE DocuMind_AI SHALL place every file and folder in the location defined by the folder layout in the Blueprint, with zero files outside that layout, except for these allowed locations: `docs/spikes`, `docs/licenses.md`, `docs/decisions.md`, `docs/traceability.md`, `backend/scripts`, the alembic folder and configuration, `deployment/README.md`, and `frontend/.env.example` (the Blueprint layout itself includes `backend/.env.example`, and no `.env.example` exists at the repository root).
5. IF a framework or dependency not listed in the Blueprint dependencies is added, THEN THE DocuMind_AI SHALL include a written justification for it in a dependency justification register (`docs/decisions.md`) before the change is merged. The justification SHALL state the dependency name, the version, and the reason no Blueprint dependency meets the need, and the register SHALL contain an entry for each non-Blueprint dependency, including alembic, httpx, pydantic-settings, python-multipart, hypothesis, react-router-dom, vitest, React Testing Library, jsdom, psutil, jinja2, and wrangler.

### Requirement 20: Testing

**User Story:** As a developer, I want tests for every feature, so that each increment is verified before the next one starts.

#### Acceptance Criteria

1. WHEN a task or feature is implemented, THE project SHALL include, where appropriate, unit tests, integration tests, API tests, and validation tests, with at least one automated test per acceptance criterion of that feature, located in `backend/tests` for backend tests, or in the Frontend test setup for Frontend features.
2. WHEN the full automated test suite is run, THE project SHALL complete with exit code 0 and zero failed and zero skipped tests before work on the next feature begins.
3. IF any automated test fails, THEN THE project SHALL report the failing test names and SHALL NOT mark the feature increment as complete.
4. THE project SHALL store all backend test fixtures in `backend/tests/fixtures`.
5. THE project SHALL implement each feature as a separate increment with exactly one commit per feature.
6. FOR ALL valid Extraction_Schema instances, serializing to JSON and parsing the result back SHALL produce an instance equal to the original in every field value (round-trip property), verified over at least 100 generated instances.
7. FOR ALL valid extracted_json values, storing the value in an extraction_records record and then loading that record SHALL produce a value equal to the original in every field (round-trip property), verified over at least 100 generated values.
8. FOR ALL Documents, WHEN the Validator is run a second time on unchanged Document data, THE Validator SHALL produce validation results identical to those of the first run, including the same set of issues and the same pass/fail outcome per rule (idempotence property).
9. FOR ALL Documents, WHEN a Document is deleted, THE system SHALL leave zero relational records, zero chunks, and zero vectors that reference the deleted document_id, and SHALL leave records of other Documents unchanged (invariant).
10. THE project SHALL NOT mark any task as completed unless its tests exist, pass, and have been verified, and THE project SHALL contain no optional tests (no task or test is marked optional).
11. THE project SHALL contain no use of skip, skipif, xfail, or importorskip in any test.
12. IF a live test depends on a service (for example Ollama, Qdrant, or PaddleOCR models) that is not available, THEN THE test SHALL fail and SHALL NOT skip, and live tests SHALL be run only when explicitly selected by a test marker, so that the default suite of criterion 2 uses fakes and needs no live service.
13. THE project SHALL maintain a criterion-to-test traceability matrix (`docs/traceability.md`) that maps every acceptance criterion to at least one automated test, and SHALL update it in the same increment in which a criterion is implemented.
14. THE project SHALL complete, test, and verify each development phase of the Phases table, and the user SHALL approve the checkpoint of that phase, before any implementation task of a later phase begins, and THE project SHALL NOT begin a later-phase task while a required earlier-phase checkpoint is unapproved.
15. WHEN a phase checkpoint is reached, THE project SHALL present the phase results (passing test run, updated `docs/traceability.md`, and recorded spike results for that phase) to the user and SHALL record the approval, or the requested changes, in `docs/decisions.md` before the next phase starts.
16. THE project SHALL complete and document each technical spike (OI-48 pypdfium2 licensing, OI-49 PaddleOCR connectivity-check configuration, OI-50 pypdfium2 password-protected PDF error handling, OI-51 display-copy evaluation) in a file under `docs/spikes` before the implementation decisions that depend on its result are finalized, and WHILE a spike result is not recorded, THE project SHALL treat the dependent behavior as Open and SHALL NOT assume it.

### Requirement 21: Performance and Resource Limits

**User Story:** As a user on consumer hardware, I want predictable resource use, so that the system runs on my local machine.

#### Acceptance Criteria

1. THE DocuMind_AI SHALL document, for each selected Local_LLM and OCR model, the minimum RAM (in GB), minimum free disk space (in GB), minimum CPU core count, and GPU VRAM (in GB) or a statement that no GPU is required (see Open Item OI-18).
2. WHILE OCR or LLM processing is running, THE Backend SHALL respond to GET /api/health within 1 second and to GET /api/documents within 3 seconds for the 95th percentile of requests, on hardware that meets the documented minimum requirements and with a library of up to 1,000 Documents (target latency is an Open Item, OI-34; the 1,000-Document library size is a proposed default, pending Open Item OI-38).
3. WHEN a user uploads a Document, THE Backend SHALL return the upload response within 5 seconds of receiving the complete file, without waiting for OCR or LLM processing to finish, and the response SHALL indicate that the Document's status is PENDING or PROCESSING (decided: processing runs as asynchronous background jobs, see OI-15; 5 seconds is a proposed default, pending Open Item OI-34).
4. IF OCR or LLM processing fails technically (an error, an unavailable service, or an invalid response after the retries of Requirement 14.5) or exceeds the 10-minute per-document budget, THEN THE Backend SHALL stop processing that Document, set its status to FAILED with failed_stage and last_error, retain the uploaded file and the data of completed stages, keep the Document eligible for Retry under Requirement 23.8, and continue to serve other API requests; low-confidence or uncertain classification is not a failure and leads to NEEDS_REVIEW under Requirement 5 (10 minutes is a proposed default, pending Open Item OI-36).
5. IF the free disk space of the host is below MIN_FREE_DISK_GB (default 5) or the total installed RAM of the host is below MIN_TOTAL_RAM_GB (default 8) when a Document is uploaded, THEN THE Backend SHALL reject the upload with an error indication identifying the insufficient resource, and SHALL leave existing Documents unchanged; the Backend SHALL NOT use instantaneous free RAM for this check, and SHALL bound resource use by the job concurrency limit of Requirement 23.1 (MIN_FREE_DISK_GB and MIN_TOTAL_RAM_GB are decided settings, Requirement 24; whether these values suffice for the selected models remains an Open Item, OI-18).
6. THE project SHALL verify criterion 2 by an automated background-load test that runs fake slow stages while measuring the response times of GET /api/health and GET /api/documents, and by a documented manual measurement with the real OCR and LLM components.

### Requirement 22: Security

**User Story:** As a user, I want the application protected against misuse, so that my local data is safe.

#### Acceptance Criteria

1. WHEN the Backend receives a request, THE Backend SHALL validate the request body, query parameters, and path parameters against their Pydantic schemas before executing any business logic.
2. IF a request fails Pydantic schema validation, THEN THE Backend SHALL reject the request, SHALL return an error response identifying each invalid field, and SHALL NOT modify any stored data (error response format is an Open Item, OI-16).
3. WHEN the Upload_Service stores an uploaded file, THE Upload_Service SHALL save the file under a server-generated unique name and SHALL NOT use any part of the user-supplied filename, including path separators or ".." sequences, as the storage path.
4. IF a user-supplied filename is longer than 255 characters or contains path separators or ".." sequences, THEN THE Upload_Service SHALL store the file under the server-generated name and SHALL keep the user-supplied filename only as display metadata with path characters removed and a maximum of 255 characters.
5. WHEN a browser request arrives with an Origin header, THE Backend SHALL include CORS allow headers in the response only IF the Origin exactly matches one of the configured Frontend origins (see Open Item OI-03).
6. IF a browser request arrives with an Origin header that does not match any configured Frontend origin, THEN THE Backend SHALL omit CORS allow headers from the response, and SHALL NOT use a wildcard ("*") origin.
7. THE Backend SHALL execute all database access through SQLAlchemy parameterized queries and SHALL NOT build SQL statements by concatenating or interpolating user-supplied values into SQL text.
8. THE Upload_Service SHALL enforce the MAX_UPLOAD_MB size limit, the MAX_PDF_PAGES page limit, the supported formats (PDF, JPG, JPEG, PNG), and the rejection of encrypted and corrupt PDFs of Requirement 1 before any OCR or LLM processing starts, with each rejection message naming the limit or reason.

### Requirement 23: Background Job Robustness

**User Story:** As a user, I want background processing to stay stable and recoverable, so that long jobs never corrupt data or leave documents stuck.

#### Acceptance Criteria

1. THE Backend SHALL run Processing_Jobs in a bounded worker pool whose size is set by the environment variable MAX_CONCURRENT_JOBS (default 1; decided setting, Requirement 24; no other variable name, such as WORKER_CONCURRENCY, is used), and SHALL keep jobs beyond that limit queued (Processing_Job status queued) until a worker is free, with the Document status PENDING for a newly uploaded Document and PROCESSING for a Document whose job was started from any other status, because the Transition_Table has no transition to PENDING.
2. THE Backend SHALL open a separate database session for each stage of a Processing_Job and SHALL NOT share a request-scoped session with a background stage.
3. WHEN the Backend starts (startup sweep), THE Backend SHALL find every Document with status PROCESSING and every unfinished Processing_Job left by a previous run, SHALL mark each running Processing_Job and its Document as FAILED, SHALL set failed_stage to the stage that was running or was about to start and last_error to a description of the interruption, SHALL write an audit log entry for each transition, and SHALL keep each such Document eligible for Retry under criterion 8; a queued Processing_Job whose Document has status PENDING SHALL be queued again instead of failed (see OI-54).
4. THE Backend SHALL configure a SQLite busy_timeout (proposed default 5,000 milliseconds) on every Relational_Store connection, so that concurrent writers wait instead of failing immediately.
5. IF a user requests DELETE /api/documents/{id} for a Document whose status is PROCESSING, THEN THE Backend SHALL reject the request with an HTTP 409 CONFLICT response and SHALL NOT modify any stored data.
6. WHEN OCR is run again for a Document, THE Backend SHALL replace the existing OCR results and SHALL reset the downstream data of that Document (extraction records, validation results, document chunks, and Vector_Store vectors) before storing new results.
7. IF the number of queued Processing_Jobs has reached MAX_QUEUED_JOBS (default 20; decided setting, Requirement 24) when an upload is submitted, THEN THE Backend SHALL reject the upload with an error response (HTTP 429, a proposed default) whose message states that the processing queue is full, names the MAX_QUEUED_JOBS limit, and asks the user to retry later, and SHALL NOT store the file or create a documents record or Processing_Job.
8. THE Backend SHALL provide POST /api/documents/{id}/retry, and WHEN it is requested for an existing Document with status FAILED and a non-empty failed_stage, THE Backend SHALL create a Processing_Job, move the Document from FAILED to PROCESSING under the Transition_Table, and return HTTP 202 with the Processing_Job id and the Document status.
9. IF POST /api/documents/{id}/retry is requested for a Document that does not exist, THEN THE Backend SHALL return an HTTP 404 response, and IF the Document status is not FAILED (including NEEDS_REVIEW), THEN THE Backend SHALL return an HTTP 409 CONFLICT response whose message names the current status, and in both cases SHALL create no Processing_Job and change no stored data.
10. WHEN a Retry runs, THE Backend SHALL resume the pipeline at the stage recorded in failed_stage, SHALL NOT repeat any earlier stage that succeeded (for example OCR), SHALL reuse the stored results of those stages, and SHALL replace only the data of the failed stage and of the stages after it.
11. WHEN a Retry resumes at classification (failed_stage classification), THE Backend SHALL reuse the stored OCR results and the stored page images, run classification, and continue the pipeline, where a classification result of low confidence, unclassified type, or empty text again leads to NEEDS_REVIEW under Requirement 5 and not to FAILED.
12. WHEN a Retry resumes at indexing (failed_stage indexing), THE Backend SHALL apply Requirement 9.11 (reuse stored chunks, re-embed, upsert vectors, without repeating OCR, classification, or extraction), set index_status to indexed on success, and then determine the final Document status through the escalation decision function from the stored results of the earlier stages without re-running them.
13. IF a Retry fails again, THEN THE Backend SHALL set the Document status to FAILED with the new failed_stage and last_error, and SHALL allow further Retry requests.
14. THE project SHALL include automated tests, using fakes, for each recovery scenario: the startup sweep (criterion 3), Retry from a FAILED Document (criteria 8 to 10), classification Retry (criterion 11), indexing Retry (criterion 12 and Requirement 9.11), and Retry rejection from a status other than FAILED (criterion 9).

### Requirement 24: Configuration Settings

**User Story:** As a developer, I want every tunable limit set through environment variables with documented defaults, so that I can adapt the system to my machine without changing code.

#### Acceptance Criteria

1. THE Backend SHALL read each setting of the settings summary table below from the environment variable of the same name and SHALL use the listed default WHEN the variable is unset, and THE Frontend SHALL read POLL_INTERVAL_MS from the build-time variable VITE_POLL_INTERVAL_MS.
2. THE DocuMind_AI SHALL list every Backend setting with its default value in `backend/.env.example` and VITE_POLL_INTERVAL_MS with its default value in `frontend/.env.example`.
3. IF a Backend setting has an invalid value (a non-numeric or non-positive value for a numeric setting, a CONFIDENCE_THRESHOLD outside 0.00 to 1.00, or a REMOTE_MODE other than true or false), THEN THE Backend SHALL refuse to start and show an error message naming the variable and the invalid value, and a setting that is merely unset SHALL NOT count as a missing required variable under Requirement 18.7.
4. IF VITE_POLL_INTERVAL_MS has an invalid value, THEN THE Frontend SHALL use the default of 2000 milliseconds and log a warning naming the variable to the browser console.
5. THE Backend SHALL use the name MAX_CONCURRENT_JOBS for the worker pool size and SHALL NOT define or read any alias for it.
6. THE project SHALL include automated tests that verify, for each setting, the default value, an overridden value, and the rejection of an invalid value.

Settings summary (decided settings; defaults as listed):

| Name | Purpose | Default |
|---|---|---|
| MAX_UPLOAD_MB | Maximum accepted upload size in megabytes (Requirement 1.4) | 25 |
| MAX_PDF_PAGES | Maximum accepted PDF page count (Requirement 1.9) | 100 |
| MAX_CONCURRENT_JOBS | Size of the background worker pool (Requirement 23.1) | 1 |
| MAX_QUEUED_JOBS | Queue depth at which new uploads are rejected with a clear message (Requirement 23.7) | 20 |
| MIN_FREE_DISK_GB | Minimum free disk space in GB required to accept an upload (Requirement 21.5) | 5 |
| MIN_TOTAL_RAM_GB | Minimum total installed RAM in GB required to accept an upload (Requirement 21.5) | 8 |
| OCR_MAX_SIDE_PX | Cap on the longest side of a page image when resizing for OCR (Requirement 3.2) | 2600 |
| CHUNK_MAX_CHARS | Maximum characters per indexed chunk (Requirement 9.1) | 500 (changed from 1000 by D-CHUNK-500) |
| CHAT_TIMEOUT_S | Time limit in seconds for a chat answer (Requirement 11.1) | 60 |
| CONFIDENCE_THRESHOLD | Classification Confidence_Score below which a Document goes to NEEDS_REVIEW (Requirements 5.4 and 14.4) | 0.80 |
| REMOTE_MODE | Requires API_AUTH_TOKEN when true (Requirement 15.11) | false |
| POLL_INTERVAL_MS (Frontend variable VITE_POLL_INTERVAL_MS) | Frontend status polling interval in milliseconds (Requirement 12.8) | 2000 |

## Technical Constraints

1. Frontend: React, TypeScript, Vite, Tailwind CSS, Lucide React.
2. Backend: Python, FastAPI, Uvicorn, Pydantic, SQLAlchemy.
3. AI and OCR: PaddleOCR, OpenCV, Pillow, pypdfium2 (approved replacement of PyMuPDF), Ollama, a Qwen instruction model (about 4B parameters, quantized; hardware dependent; license to be checked), Sentence Transformers.
4. Data: SQLite (relational), Qdrant (vectors, collection `documind_chunks`), local folders for files.
5. Keyword search: BM25 (library to be selected; SQLite FTS5 bm25 is the proposed candidate).
6. Optional or later: LangChain (optional), LangGraph (Phase 7).
7. Tooling: Docker Desktop (free for eligible use), Git and GitHub.
8. Hosting: Cloudflare Pages (static frontend); Cloudflare Workers (optional lightweight proxy only); Cloudflare Tunnel (optional).
9. Local ports: Frontend 5173, Backend 8000, Ollama 11434, Qdrant 6333.
10. LLM use is limited to classification, extraction, summaries, and grounded Q&A. Calculations, duplicate checks, validation, database writes, and rules use deterministic Python.
11. The computer, Backend, and supporting services must be running for any remote access.
12. API surface defined by the Blueprint: POST /api/documents/upload; GET /api/documents; GET /api/documents/{id}; DELETE /api/documents/{id}; POST /api/documents/{id}/extract; POST /api/documents/{id}/validate; POST /api/documents/{id}/review; POST /api/search; POST /api/chat; GET /api/health. An OCR trigger endpoint is added by this document (path is an Open Item, OI-14). Endpoints added by this document with decided paths: POST /api/documents/{id}/retry (Requirement 23.8) and GET /api/documents/{id}/pages/{page}/image with optional `?variant=ocr` (Requirement 3.8); POST /api/documents/{id}/extract additionally accepts an optional document_type override (Requirement 6.11).
13. Database tables defined by the Blueprint (SQLite): documents, ocr_results, extraction_records, validation_results, review_records, document_chunks. Additions approved by this document: the processing_jobs table, an FTS index over document_chunks, and the documents columns failed_stage, last_error, review_reason, escalated, and index_status (audit log and chat history tables remain an Open Item, OI-06).
14. Folder layout: as defined in the Blueprint (`frontend/`, `backend/`, `data/`, `qdrant/storage`, `deployment/`, `docs/`, `.gitignore`, `README.md`, `LICENSE`), with the allowed exceptions of Requirement 19.4; the layout includes `backend/.env.example`, and there is no `.env.example` at the repository root.
15. Processing: OCR, classification, extraction, and other long workflows run as asynchronous background jobs with Document_Status values and frontend polling; POST /api/chat is synchronous initially.

## Dependencies

| Area | Dependency | Purpose | Free option and note |
|---|---|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, Lucide React | UI | Open source |
| Backend | FastAPI, Uvicorn, Pydantic, SQLAlchemy | API, validation, ORM | Open source |
| OCR | PaddleOCR | Text and bounding boxes | Open source; Windows and Python version compatibility is an Open Item |
| Imaging | OpenCV, Pillow, pypdfium2 | Preprocessing, PDF rendering | Open source; pypdfium2 replaces PyMuPDF (AGPL or commercial) as an approved amendment; permissive license to be verified and recorded in `docs/licenses.md` |
| LLM runtime | Ollama | Local inference | Free |
| LLM model | Qwen instruction model, about 4B quantized | Classification, extraction, Q&A | License and model tag to be verified (OI-43); RAM limits are an Open Item |
| Embeddings | Sentence Transformers | Local embeddings | Open source; model not selected |
| Relational | SQLite | Metadata | Bundled |
| Vector | Qdrant (local) | Vector search | Free; Docker or local mode (Open Item) |
| Keyword | BM25 library | Keyword ranking | Not selected |
| Orchestration | LangChain (optional), LangGraph (Phase 7) | Chains, agent graph | Open source; necessity is an Open Item |
| Containers | Docker Desktop | Run Qdrant and services | Free for eligible use only; verify terms |
| Source control | Git, GitHub | Versioning | Free |
| Hosting | Cloudflare Pages, Tunnel, Workers (optional) | Frontend hosting, remote access | Free tier; verify limits |

Non-Blueprint dependencies (each needs an entry in the dependency justification register of Requirement 19.5):

| Dependency | Area | Purpose |
|---|---|---|
| alembic | Backend | Database migrations |
| httpx | Backend | HTTP client for Ollama and tests |
| pydantic-settings | Backend | Environment-based configuration |
| python-multipart | Backend | Multipart file upload parsing for FastAPI |
| hypothesis | Backend tests | Property-based tests (Requirement 20) |
| psutil | Backend | Disk and installed-RAM checks (Requirement 21.5) |
| jinja2 | Backend | Prompt or report templates |
| react-router-dom | Frontend | Page routing |
| vitest | Frontend tests | Frontend test runner |
| React Testing Library | Frontend tests | Component tests |
| jsdom | Frontend tests | DOM environment for tests |
| wrangler | Deployment | Cloudflare Pages and Worker deployment |

## Phases (Aligned to Blueprint Roadmap)

| Phase | Name | Scope | Requirements covered |
|---|---|---|---|
| 1 | Foundation and UI | React, TypeScript, Vite setup; FastAPI setup; API communication; dashboard UI; Docker and Qdrant setup; SQLite setup | 12, 13, 19, 20, 22 |
| 2 | OCR Engine | Upload with validation (formats, size, page count, encrypted and corrupt PDFs); PDF rendering with pypdfium2; OpenCV preprocessing; PaddleOCR as background jobs; OCR-input and display page images; status polling; results display; persistence; retry from failed stage; startup sweep; settings | 1, 2, 3, 4, 23, 24 |
| 3 | AI Classification and Extraction | Ollama; LLM integration; classification; invoice, receipt, contract schemas; lenient structured extraction | 5, 6 |
| 4 | Validation and Review | Pydantic validation; business rules; duplicate detection; Review_Center; manual correction with strict validation; extraction status | 7, 8 |
| 5 | Document Search | Chunking; local embeddings; Qdrant; keyword, semantic, hybrid search | 9, 10 |
| 6 | RAG and Chat | Retrieval pipeline; context building; chat UI; source references; page citations | 11 |
| 7 | AI Workflow Agent | Routing; processing states and transition table; LangGraph; conditional processing; review escalation; audit logs | 14 |
| 8 | Deployment and Evaluation | Docker; Cloudflare Pages; optional Tunnel; API security; OCR and extraction evaluation; README; demo video | 15, 16, 17 |

Requirements 17 to 24 apply to all phases. Phase gating (Requirement 20.14): a later phase starts only after the earlier phase is completed, tested, verified, and its checkpoint is approved by the user. Indexing Retry (Requirement 9.11 and 23.12) belongs to Phase 5.

Recommended first milestone (Blueprint): a working local app with a React dashboard, FastAPI backend, upload and OCR pipeline, SQLite, and Ollama.

## Gaps, Conflicts, and Risks (Open Items)

The items below were found in the Blueprint or introduced by this document. Items marked "Resolved" were decided by the user and are kept for traceability. All other items are still open and each needs a user decision before design.

### A. Security and Access

| ID | Item | Why it matters |
|---|---|---|
| OI-01 | No authentication or user model is defined, yet Phase 8 requires API security and secured exposure. | Cannot design access control, ownership of documents, or reviewer identity (review_records has no reviewer field). |
| OI-02 | Resolved: MAX_UPLOAD_MB default 25, MAX_PDF_PAGES default 100, formats PDF/JPG/JPEG/PNG, configurable through environment variables listed in `backend/.env.example`; unsupported, oversize, over-page-limit, encrypted, and corrupt files are rejected with messages naming the limit or reason (Requirements 1.3, 1.4, 1.9, 1.10, 22.8). The content-type detection method stays open under OI-42. Original item: upload size limit and file validation rules (content sniffing, page count limit, malformed or password-protected PDFs) were not defined. | Needed for Requirement 1 and 22. |
| OI-03 | Cloudflare Pages serves HTTPS, and the Backend runs on http://localhost. Browsers block this as mixed content, and CORS is needed. | Remote use requires Cloudflare Tunnel or an equivalent HTTPS path. The Blueprint lists Tunnel as optional. |
| OI-04 | Privacy of sample and evaluation documents in `data/evaluation` and in the public GitHub repository is not addressed. | Real invoices or contracts may contain personal data. Use synthetic or anonymized samples. |

### B. Data Model Gaps

| ID | Item | Why it matters |
|---|---|---|
| OI-05 | Partially resolved: the value set of documents.status is decided (PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED; see Glossary and Requirement 14). Value sets for extraction_records.extraction_status (proposed: succeeded, invalid, failed), review_records.reviewer_status (proposed: approved, corrected), and documents.index_status (proposed: not_indexed, indexed, failed) remain open. Decided: documents.review_reason with the values low_confidence, unclassified, empty_text, extraction_invalid, and validation_failed (Requirement 14.9), set only for NEEDS_REVIEW. | Needed for workflow, dashboard counts, and review queues. |
| OI-06 | Partially resolved: processing_jobs and the documents columns failed_stage, last_error, escalated, and index_status are approved. No table for audit logs or chat history is defined, although Phase 7 requires audit logs and Phase 6 implies conversations. | Phase 7 and 6 cannot be implemented as written. The audit log must now also record review_reason, failed_stage, and document_type overrides (Requirements 6.13, 14.15). |
| OI-07 | Bounding boxes have no storage field in ocr_results. | Requirement 4.2 and the side-by-side review view cannot persist box data. |
| OI-08 | Confidence scores (classification, OCR, per-field extraction) have no storage field, although the Blueprint says confidence must be evaluated. | Needed for review routing (Requirements 5 and 14). |
| OI-09 | Extraction field lists for invoice, receipt, and contract are not defined (the receipt schema is required to include document_number). | Needed for the Pydantic schemas and validation rules. |
| OI-10 | Behavior for documents that are not invoice, receipt, or contract is not defined (decided flow: unclassified, NEEDS_REVIEW with review_reason, reviewer document_type override through POST /api/documents/{id}/extract valid only from NEEDS_REVIEW, Requirement 6.11 to 6.14; the value name "unclassified" stays a proposed default). | Needed for Requirement 5.5. |
| OI-11 | file_hash duplicate detection scope is unclear: exact file duplicate on upload (Requirement 1.6), versus semantic duplicate in validation (Requirement 7.4). Proposed semantic duplicate keys: vendor, document number, and total (invoice, receipt), party names and contract date (contract), counting only Documents uploaded earlier. No unique constraint is stated. | Needed for Requirements 1.6 and 7.4. |
| OI-12 | Cascade rules for delete (files, chunks, vectors, derived records) are not specified, and no transactional approach across SQLite, Qdrant, and the file system is given. | Risk of orphaned vectors and files (Requirement 2.6). |
| OI-13 | Resolved: indexing uses OCR text only, corrected values are not indexed, and NEEDS_REVIEW Documents are indexed once OCR text exists, so search is not gated on review (Requirements 8.10 and 9.1). Original item: the Blueprint did not say which value is used for search, indexing, and downstream use. | Needed for Requirements 8.10 and 9.1. |

### C. API Gaps

| ID | Item | Why it matters |
|---|---|---|
| OI-14 | Partially resolved: POST /api/documents/{id}/retry and GET /api/documents/{id}/pages/{page}/image are decided (Requirements 23.8 and 3.8). Still open: no endpoint to trigger OCR (path undecided; it returns 202 with a job id and Document status), to fetch chunks, to fetch review data, or to query job or processing status (polling uses GET /api/documents/{id}). | Phase 2 and Phase 4 UI flows need them. |
| OI-15 | Resolved: OCR, classification, extraction, and long workflows run as asynchronous background jobs with processing statuses and frontend polling; POST /api/chat is synchronous initially with CHAT_TIMEOUT_S (default 60). The job mechanism (FastAPI BackgroundTasks, queue, or threads) is a design decision within Requirement 23. | Affects timeouts, progress display, and Requirement 21.3. |
| OI-16 | Error response format, pagination, and filtering for GET /api/documents are not defined. | Needed for consistent frontend handling. |

### D. AI and OCR Risks

| ID | Item | Why it matters |
|---|---|---|
| OI-17 | PaddleOCR compatibility with Windows and with the installed Python version, plus first-run model downloads (internet needed once, disk size; runtime offline behavior is covered by Requirement 18.8). A fallback OCR engine is not named. The exact setting that disables the PaddleOCR connectivity check is an Open spike (OI-49). | Phase 2 risk. |
| OI-18 | The Qwen model size, exact variant, and license are not fixed ("about 4B", "check license"). RAM and VRAM limits of the target machine are unknown. | Affects quality, speed, and feasibility on consumer hardware. |
| OI-19 | No embedding model is specified. Its language coverage, size, and license are unknown. | Needed for Phase 5. |
| OI-20 | The BM25 library is not specified (SQLite FTS5 bm25 is the proposed candidate). | Needed for Phase 5 keyword search. |
| OI-21 | OCR language support (for example English and Malay) is unspecified. | Affects PaddleOCR model choice and accuracy. |
| OI-22 | Handling of PDFs with an embedded text layer versus scanned pages is not defined (use the text layer, or always OCR). | Affects accuracy, speed, and Requirement 3.6. |
| OI-23 | Resolved (setting): CONFIDENCE_THRESHOLD with default 0.80 is a decided setting (Requirement 24); low confidence leads to NEEDS_REVIEW with review_reason low_confidence and is not an error. Whether 0.80 gives good results is tuned during evaluation. Escalation uses classification confidence only, and per-field confidence is informational. | Needed for review routing. |
| OI-24 | LLM context window versus long documents (chunking for extraction) is not addressed. | Long contracts may exceed the model context. |
| OI-25 | Hybrid search scoring is proposed as a weighted sum with weights 0.5 and 0.5 over normalized scores (Requirement 10.3) and remains a proposed default. | Needed for Requirement 10.3. |

### E. Infrastructure and Tooling

| ID | Item | Why it matters |
|---|---|---|
| OI-26 | Qdrant is run with Docker, while Docker Desktop licensing depends on the user's eligibility. Qdrant also offers an embedded local mode that needs no Docker (Requirement 15.1 allows either). | Decide between Docker and local mode; the Blueprint lists Docker as a stack item. |
| OI-27 | Resolved: Ollama runs natively on the host by default, with an optional Compose profile for containerized Ollama (Requirements 15.1 and 15.10). Original item: whether Ollama runs in Docker or natively on the host was not stated. | Affects GPU access and the Compose design. |
| OI-28 | LangChain is marked optional. It may be an unnecessary dependency given the "no unnecessary dependencies" rule. | Decision needed before Phase 3 or 5. |
| OI-29 | Partially resolved: replacing PyMuPDF (AGPL or commercial license) with pypdfium2 is an approved amendment of the Blueprint. The pypdfium2 license is not assumed: it is Open until the spike OI-48 records the verified result in `docs/spikes/pypdfium2-license.md` and `docs/licenses.md` (Requirement 16.8). | Keeps the project license choice free of AGPL constraints. |
| OI-30 | The backend stack requires authenticated, secured exposure, but how Cloudflare Access or an API key would be used within free limits is not described (Requirement 15.6 proposes a bearer token through API_AUTH_TOKEN). | Links to OI-01 and OI-03. |

### F. Process and Document Consistency

| ID | Item | Why it matters |
|---|---|---|
| OI-31 | The roadmap phase order differs from the Kiro stage table ordering in the Blueprint. This document follows the roadmap. | Confirm which order is authoritative. |
| OI-32 | Evaluation datasets, metrics (for example character error rate, field-level accuracy), and target values are not defined. | Needed for Requirement 16. |
| OI-33 | The Blueprint's folder layout has `qdrant/storage` and `data/` at the repository root, while the stated tools may write there as Docker volumes; `.gitignore` handling is not specified. | Risk of committing data or model files. |
| OI-34 | Non-functional targets (processing time per page, search latency, concurrent users) are not defined. Phase 1 assumes a single local user. | Requirement 21 has no measurable thresholds. |

### G. Assumptions Introduced by the Refined Acceptance Criteria

The refined acceptance criteria introduced the values below. They are PROPOSED DEFAULTS, not decisions, unless marked Resolved. Each needs a user decision before design. Values that fall under an earlier Open Item (OI-05, OI-09, OI-11, OI-16, OI-23, OI-25, OI-32, OI-34) stay open under that item.

| ID | Item | Why it matters |
|---|---|---|
| OI-35 | PDF pages are rendered at 300 DPI, and preprocessing steps run in the order grayscale, resizing, contrast adjustment, denoising, deskewing, thresholding (Requirement 3). | DPI affects OCR accuracy, memory, and disk use. Step order affects image quality. |
| OI-36 | Timeouts and retries: OCR 30 s per page, classification 60 s, extraction 120 s, indexing configurable, chat answer CHAT_TIMEOUT_S (default 60 s), vector search 5 s, up to 3 retries per stage, health check 2 s per service and 5 s overall, frontend request 30 s (configurable, per-call override for chat), deletion 30 s, Compose startup 120 s, whole-document processing budget 10 minutes. | Slow consumer hardware may exceed these values, and each one drives failure behavior. |
| OI-37 | Chunk size of at most CHUNK_MAX_CHARS characters (default 500, changed from 1000 by D-CHUNK-500, a decided setting; overlap and splitting boundaries undefined), search query limit of 1 to 1,000 characters, chat question limit of 1 to 2,000 characters, 10 search results, 5 chat chunks and Citations. | Affects retrieval quality, embedding model input limits, and LLM context size (links to OI-24 and OI-45). |
| OI-38 | Sizing assumptions: non-commercial personal portfolio use, 100 documents, 10 concurrent users, a library of up to 1,000 Documents for latency targets, and the upload resource checks. Decided settings (Requirement 24): MAX_CONCURRENT_JOBS 1, MAX_QUEUED_JOBS 20, MIN_FREE_DISK_GB 5, MIN_TOTAL_RAM_GB 8. | Phase 1 assumes a single local user (OI-34). These numbers decide free-tier fit and the resource check in Requirement 21.5. |
| OI-39 | Resolved: the LICENSE file uses the MIT license, a permissive choice, unless the user changes it (Requirement 16.6). Original item: the license to put in the LICENSE file was not chosen. | Previously constrained by the PyMuPDF AGPL license (OI-29, now resolved). |
| OI-40 | Resolved: Docker Compose starts the Backend and Qdrant (Qdrant may use local mode instead), Ollama runs natively on the host by default, and an optional Compose profile can run Ollama in a container (Requirements 15.1, 15.2, 15.10). Original item: the criteria assumed Backend, Ollama, and Qdrant all run in Compose. | GPU access, model storage, and startup time differ (extends OI-26 and OI-27). |
| OI-41 | Validator parameters: recognized date formats, monetary range 0.00 to 999,999,999.99, total-consistency tolerance and rounding, duplicate keys (vendor, document number, and total for invoice and receipt, with document_number added to the receipt schema; party names and contract date for contract, proposed), counting only earlier-uploaded Documents ordered by uploaded_at then id, and details limit of 1,000 characters. | Needed for deterministic rules and for the schemas in OI-09. |
| OI-42 | Upload details: hash algorithm for file_hash, method for detecting content type (header only or file signature), and the 5 second upload response target. | Affects duplicate detection (OI-11) and rejection of renamed files. |

### H. Items Added by the Approved Amendments

| ID | Item | Why it matters |
|---|---|---|
| OI-43 | Open (spike): the exact Qwen model tag, its license, and its quantization are not verified. | Affects Requirement 17 licensing, RAM needs (OI-18), and extraction quality. |
| OI-44 | Open (optional): a named Cloudflare Tunnel needs a domain, and Cloudflare Access may need a payment method. | Conflicts with Requirement 17.1 (no payment method) if used; the quick tunnel or no remote access may be the only free option. |
| OI-45 | Open: the maximum input token length of the chosen Embedding_Model may be shorter than a chunk of CHUNK_MAX_CHARS (default 500) characters. | Truncated input lowers retrieval quality (links to OI-19 and OI-37). |
| OI-46 | Open: PaddleOCR cannot be interrupted safely inside a thread, so a hard 30-second per-page limit may need OCR to run in a subprocess. | Needed to enforce Requirement 4.1 and 4.4 reliably. |
| OI-47 | Open: the workspace path `d:\DocuMind AI` contains a space, and no Git repository is initialized, although Requirement 20.5 requires one commit per feature. | Paths with spaces can break scripts and tools; Git must be initialized before the first feature commit. |

### I. Technical Spikes and Items Added by the Settings, Recovery, and Review Decisions

| ID | Item | Why it matters |
|---|---|---|
| OI-48 | Open (spike): the pypdfium2 license (and the licenses of its bundled PDFium binaries) is not verified. Result to be recorded in `docs/spikes/pypdfium2-license.md` and `docs/licenses.md`. Until recorded, pypdfium2 is not assumed permissive. | Requirements 16.8 and 17; OI-29 and OI-39 depend on the result. |
| OI-49 | Open (spike): the exact configuration that disables the PaddleOCR model-source connectivity check for the pinned PaddleOCR version is not verified. Result to be recorded in `docs/spikes/paddleocr-connectivity.md`. | Requirement 18.8 (no outbound connections at runtime). |
| OI-50 | Open (spike): how pypdfium2 reports a password-protected PDF (exception type and message, and whether the page count is readable) is not verified. Result to be recorded in `docs/spikes/pypdfium2-encrypted-pdf.md`. | Requirement 1.10 (rejection naming "encrypted"). |
| OI-51 | Open (spike): whether a separate Display_Image is needed in addition to the OCR_Input_Image. Default until decided: produce the Display_Image. Final decision to be recorded in `docs/spikes/display-copy.md`. | Requirements 3.3, 3.7 to 3.11, 8.2, and 12.9; storage use. |
| OI-52 | Open: Docker availability on the development machine is not confirmed. Smoke results go to `docs/spikes/docker-smoke.md`, or the manual steps are documented where Docker is unavailable (Requirement 15.12 and 15.13). | Verifies Compose startup, health, and loopback-only binding. |
| OI-53 | Open: Requirement 7.10 selects the latest review with non-null corrected_json before the current extraction record, so an older corrected_json can take precedence over a newer re-extraction. | Stale corrected data could be validated after a re-extraction. |
| OI-54 | Open (proposed defaults): (a) semantic and hybrid search exclude vectors of Documents with index_status failed (Requirement 10.12); (b) queued jobs of PENDING Documents are re-queued by the startup sweep and not failed (Requirement 23.3); (c) a queued job started from a non-PENDING status keeps Document status PROCESSING (Requirement 23.1); (d) the queue-full rejection uses HTTP 429 (Requirement 23.7). | These fill gaps left by the decisions above and need confirmation. |

## Requirement-to-Open-Item Traceability (Summary)

| Requirement | Related Open Items |
|---|---|
| 1 | OI-02, OI-11, OI-34, OI-42, OI-50 |
| 2 | OI-05, OI-12, OI-16, OI-34, OI-36 |
| 3 | OI-22, OI-29, OI-35, OI-48, OI-51 |
| 4 | OI-02, OI-05, OI-07, OI-14, OI-17, OI-21, OI-36, OI-46 |
| 5 | OI-05, OI-08, OI-10, OI-18, OI-23, OI-36 |
| 6 | OI-05, OI-09, OI-10, OI-18, OI-24, OI-36, OI-43 |
| 7 | OI-05, OI-09, OI-11, OI-34, OI-41, OI-53 |
| 8 | OI-01, OI-05, OI-10, OI-13, OI-16, OI-34, OI-51 |
| 9 | OI-05, OI-13, OI-19, OI-26, OI-37, OI-45, OI-54 |
| 10 | OI-20, OI-25, OI-34, OI-36, OI-37, OI-54 |
| 11 | OI-01, OI-06, OI-15, OI-18, OI-36, OI-37 |
| 12 | OI-05, OI-15, OI-34, OI-36, OI-51 |
| 13 | OI-36 |
| 14 | OI-05, OI-06, OI-15, OI-23, OI-28, OI-36 |
| 15 | OI-01, OI-03, OI-26, OI-27, OI-30, OI-36, OI-40, OI-44, OI-52 |
| 16 | OI-04, OI-29, OI-32, OI-33, OI-39, OI-48 |
| 17 | OI-18, OI-26, OI-29, OI-38, OI-43, OI-44, OI-48 |
| 18 | OI-17, OI-49 |
| 19 | OI-28, OI-33 |
| 20 | OI-47, OI-48, OI-49, OI-50, OI-51 |
| 21 | OI-05, OI-15, OI-18, OI-34, OI-36, OI-38 |
| 22 | OI-02, OI-03, OI-16 |
| 23 | OI-15, OI-36, OI-38, OI-46, OI-54 |
| 24 | OI-23, OI-35, OI-37, OI-38 |
