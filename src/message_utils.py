def extract_text(response) -> str:

    content = response.content

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        texts = []

        for block in content:
            if isinstance(block, str):
                texts.append(block)

            elif isinstance(block, dict):
                if block.get("type") in (
                    "text",
                    "output_text",
                ):
                    text = block.get("text", "")

                    if isinstance(text, str):
                        texts.append(text)

        return "\n".join(texts).strip()

    return ""
