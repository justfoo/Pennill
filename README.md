# Pennill Schema

![Pennill Logo](pennill-logo.svg)

A semantic manuscript schema for literary works, particularly poetry, designed to provide structured markup for content creation and publication workflows.

## Overview

Pennill is a RelaxNG grammar that defines a comprehensive schema for structuring literary manuscripts. It provides a robust foundation for describing books with front matter, body, and back matter sections, while offering extensive support for poetic forms and metrical patterns.

## Key Features

### Document Structure

- Hierarchical book organization: front matter → body → back matter
- Support for various unit types including chapters, forewords, appendices, etc.
- Flexible fragment validation mode for modular content creation

### Content Elements

- **Block Elements**: paragraphs, blockquotes, poems, figures, lists
- **Inline Elements**: emphasis (em), strong text (strong), links, phrases, words
- **Hierarchical Headings**: 1-4 levels within units
- **Text Breaks**: For significant discontinuities in content

### Poetry Support

- Comprehensive vocabulary for poetic forms (haiku, sonnets, villanelles, etc.)
- Extensive meter specification system with foot types and line lengths
- Support for multiple cultural poetic traditions including:
  - Western classical forms
  - Japanese haiku/renku traditions
  - Welsh verse forms
  - Arabic/Persian poetic structures
  - And many more...

### Metadata & Attributes

- Language support via ISO 639/BCC 47 codes
- Targeting and linking capabilities
- Voice specification for literary elements
- Extensible form attributes with custom pattern support

## Usage

The schema can be used to:

1. Validate complete manuscript documents in assembled format
2. Validate individual content fragments in isolation
3. Provide structure for content management systems
4. Serve as basis for publication pipeline development

## Roadmap & Future Development

While this repository provides the core schema definition, future work will focus on building out publication pipelines to render Pennill-formatted XML into various formats including:

- XHTML for web publishing
- EPUB for e-book distribution
- PDF for print-ready documents

Please note that these pipeline implementations are in development and represent the intended direction rather than current capabilities

## License

This project is licensed under the Mozilla Public License Version 2.0 (MPL-2.0). See the [LICENSE](LICENSE) file for details.
